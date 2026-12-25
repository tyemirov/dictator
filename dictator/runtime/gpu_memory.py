"""Shares the memory of one GPU between the Dictator models.

A turn gives the right to load a model or to take a lease on a loaded model. Turns are
served in arrival order, one at a time. Thus, two models never load at the same time, and
a request cannot take memory for which an older request waits.

An idle model can unload to release its memory. Higgs and Pocket TTS have their own processes, which stop.
Whisper, WhisperX, and pyannote are in the main process (see `main_process_models`). Silero stays in memory.
"""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
import logging
import math
import threading
import time
from types import TracebackType
from typing import Callable, Iterator, Mapping, Protocol, Sequence

from .cancellation import STOP_CHECK_SECONDS, StopCheck, never_stop, raise_if_stopped
from .errors import DependencyError

HIGGS_TTS3 = "higgs_tts3"
POCKET_TTS = "pocket_tts"
PYANNOTE = "pyannote"
SILERO_RU = "silero_ru"

UNAVAILABLE_CODE = "dictator.runtime.gpu_memory_unavailable"
# The driver returns the memory of an ended process with a delay, and possibly in parts. During the timeout,
# insufficient memory is not an error. When the free memory does not increase for the settle time, one more model can unload.
RELEASE_TIMEOUT_SECONDS = 10.0
RELEASE_SETTLE_SECONDS = 1.0
# A smaller increase can come from a different program on the GPU, so it does not start the settle time again.
RELEASE_STEP_MIB = 64

# Policy value for the CUDA context of the main process and for small changes of the other GPU users.
DEFAULT_RESERVE_MIB = 512
# WhisperX has one model for each language. The Wav2Vec2 architecture of the model sets its memory.
WHISPERX_SIZES = ("base", "large", "1b")
WHISPER_SIZES = ("tiny", "base", "small", "medium", "large-v2", "large-v3", "turbo")
_WHISPER_ALIASES = {"large": "large-v3", "large-v1": "large-v2", "large-v3-turbo": "turbo"}
MODEL_NAMES = (
    HIGGS_TTS3,
    POCKET_TTS,
    PYANNOTE,
    SILERO_RU,
    *(f"whisper/{size}" for size in WHISPER_SIZES),
    *(f"whisperx/{size}" for size in WHISPERX_SIZES),
)
# Peak memory of one loaded model during a request. scripts/measure_gpu_memory.py measures these values.
# WhisperX processes the complete audio at once, so its memory increases with the duration. Its values are for 5 minutes.
# Higgs keeps more memory after requests with different reference clips, so its value is for repeated long requests.
MEASURED_REQUIREMENTS_MIB: Mapping[str, int] = {
    HIGGS_TTS3: 14_545,
    POCKET_TTS: 1_195,
    SILERO_RU: 406,
    "whisper/tiny": 348,
    "whisper/base": 566,
    "whisper/small": 1_716,
    "whisper/medium": 4_690,
    "whisper/large-v2": 9_782,
    "whisper/large-v3": 9_784,
    "whisper/turbo": 5_258,
    "whisperx/base": 6_050,
    "whisperx/large": 8_754,
    "whisperx/1b": 11_398,
    PYANNOTE: 11_878,
}


def whisper_model_name(model_size: str) -> str:
    """Return the name of a Whisper size in the memory table. The English variants have the same size."""
    size = model_size.removesuffix(".en")
    return f"whisper/{_WHISPER_ALIASES.get(size, size)}"


@dataclass(frozen=True)
class GpuMemory:
    """Memory of the GPU in MiB, for all services on the host."""

    free_mib: int
    total_mib: int


def read_gpu_memory() -> GpuMemory | None:
    """Return the current memory, or None on a host without a GPU."""
    import torch

    if not torch.cuda.is_available():
        return None
    try:
        free_bytes, total_bytes = torch.cuda.mem_get_info()
    except RuntimeError as exc:
        raise DependencyError(UNAVAILABLE_CODE, f"the GPU did not report its free memory: {exc}") from exc
    return GpuMemory(free_mib=free_bytes // 2**20, total_mib=total_bytes // 2**20)


def release_unused_gpu_memory() -> None:
    """Give the memory that torch keeps after a request in this process back to the driver."""
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()


@dataclass(frozen=True)
class LoadedModel:
    """One loaded model of a pool. `idle` means that it can unload now."""

    model: str
    last_used: float
    idle: bool
    handle: object


class ModelPool(Protocol):
    """Owner of models that can unload. Its methods must not wait for a turn.

    A pool lists each model until its memory is released. It reports each unload, except those of
    `unload_idle_model`, with `GpuMemoryCoordinator.model_unloaded`.
    """

    def loaded_models(self) -> Sequence[LoadedModel]:
        ...

    def unload_idle_model(self, handle: object) -> bool:
        """Unload a model and return True, or return False if a request took it."""
        ...


@dataclass(frozen=True)
class GpuMemoryConfig:
    """Measured memory requirement of each model, and the memory that must stay free after a load."""

    reserve_mib: int = DEFAULT_RESERVE_MIB
    requirements_mib: Mapping[str, int] = field(default_factory=lambda: MEASURED_REQUIREMENTS_MIB)

    def requirement_mib(self, model: str) -> int:
        requirement = self.requirements_mib.get(model)
        if requirement is None:
            raise DependencyError(
                "dictator.runtime.gpu_memory_requirement_missing",
                f"the GPU memory table has no requirement for the model {model!r}",
            )
        return requirement


class GpuMemoryBusy(Exception):
    """A load that must not wait cannot start now."""


class GpuMemoryCoordinator:
    """Gives turns to model loads and unloads idle models when a load needs their memory."""

    def __init__(
        self,
        config: GpuMemoryConfig,
        *,
        read_memory: Callable[[], GpuMemory | None] = read_gpu_memory,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.read_memory = read_memory
        self.clock = clock
        self._changed = threading.Condition()
        self._turns: deque[Turn] = deque()
        self._pools: list[ModelPool] = []
        self._resident_mib = 0
        self._last_stop = -math.inf

    def add_pool(self, pool: ModelPool) -> None:
        self._pools.append(pool)

    def turn(self, should_stop: StopCheck = never_stop, *, wait: bool = True) -> "Turn":
        """Return the next turn. The caller must end it. Without `wait`, raise GpuMemoryBusy if others are first."""
        turn = Turn(self, should_stop, wait)
        with self._changed:
            if self._turns and not wait:
                raise GpuMemoryBusy
            self._turns.append(turn)
            try:
                while self._turns[0] is not turn:
                    self._changed.wait(STOP_CHECK_SECONDS)
                    raise_if_stopped(should_stop)
            except BaseException:
                self._remove(turn)
                raise
        return turn

    @contextmanager
    def resident_load(self, model: str, should_stop: StopCheck = never_stop) -> Iterator[None]:
        """Load a model that stays in memory until the service stops."""
        with self.turn(should_stop) as turn:
            turn.make_room(model)
            yield
            turn.loaded(model)
            if self.read_memory() is not None:
                self._resident_mib += self.config.requirement_mib(model)

    def end(self, turn: "Turn") -> None:
        with self._changed:
            self._remove(turn)

    def _remove(self, turn: "Turn") -> None:
        if turn in self._turns:
            self._turns.remove(turn)
            self._changed.notify_all()

    def model_unloaded(self, model: str, reason: str) -> None:
        """Record the unload of a model. A pool calls this before it removes the model from its list."""
        self._last_stop = self.clock()
        logging.info("stopped gpu model %s: %s", model, reason)

    def releasing(self, now: float) -> bool:
        """Tell whether the memory of an unloaded model can still become free."""
        return now < self._last_stop + RELEASE_TIMEOUT_SECONDS

    def release_settled(self, now: float, increased_at: float) -> bool:
        """Tell whether the free memory did not increase during the settle time."""
        return now - max(increased_at, self._last_stop) >= RELEASE_SETTLE_SECONDS

    def loaded_models(self) -> list[tuple[ModelPool, LoadedModel]]:
        """Return each loaded model that can unload when it is idle."""
        return [(pool, loaded_model) for pool in self._pools for loaded_model in pool.loaded_models()]

    @property
    def resident_mib(self) -> int:
        return self._resident_mib


class Turn:
    """The right to load one model."""

    def __init__(self, coordinator: GpuMemoryCoordinator, should_stop: StopCheck, wait: bool) -> None:
        self._coordinator = coordinator
        self._should_stop = should_stop
        self._wait = wait
        self._load_started = coordinator.clock()

    def __enter__(self) -> "Turn":
        return self

    def __exit__(
        self, error_type: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.end()

    def end(self) -> None:
        self._coordinator.end(self)

    def make_room(self, model: str) -> None:
        """Return when the GPU has sufficient memory for the model. Unload idle models if necessary."""
        coordinator = self._coordinator
        highest_mib, increased_at = 0, coordinator.clock()
        while (memory := coordinator.read_memory()) is not None:
            now = coordinator.clock()
            if memory.free_mib >= highest_mib + RELEASE_STEP_MIB:
                highest_mib, increased_at = memory.free_mib, now
            required_mib = coordinator.config.requirement_mib(model) + coordinator.config.reserve_mib
            loaded_models = coordinator.loaded_models()
            loaded_mib = sum(coordinator.config.requirement_mib(loaded.model) for _, loaded in loaded_models)
            # A loaded model can use less memory now than during a request, so the free memory is not sufficient alone.
            unassigned_mib = memory.total_mib - coordinator.resident_mib
            if min(memory.free_mib, unassigned_mib - loaded_mib) >= required_mib:
                logging.info(
                    "loading gpu model %s: %d MiB free, %d MiB required", model, memory.free_mib, required_mib
                )
                break
            if not self._wait:
                raise GpuMemoryBusy
            raise_if_stopped(self._should_stop)
            possible_mib = min(memory.free_mib + loaded_mib, unassigned_mib)
            releasing = coordinator.releasing(now)
            if possible_mib >= required_mib:
                if not releasing or coordinator.release_settled(now, increased_at):
                    self._unload_oldest_idle_model(model, memory, loaded_models)
            elif unassigned_mib < required_mib or not releasing:
                raise DependencyError(
                    UNAVAILABLE_CODE,
                    f"the model {model!r} needs {required_mib} MiB of GPU memory,"
                    f" but only {max(0, possible_mib)} MiB can become free",
                )
            time.sleep(0.02 if releasing else STOP_CHECK_SECONDS)
        self._load_started = coordinator.clock()

    def loaded(self, model: str) -> None:
        """Write the result of a load to the log."""
        memory = self._coordinator.read_memory()
        logging.info(
            "loaded model %s in %.1f s, %s",
            model,
            self._coordinator.clock() - self._load_started,
            "no gpu" if memory is None else f"{memory.free_mib} MiB of gpu memory free",
        )

    def _unload_oldest_idle_model(
        self, model: str, memory: GpuMemory, loaded_models: Sequence[tuple[ModelPool, LoadedModel]]
    ) -> None:
        for pool, loaded_model in sorted(loaded_models, key=lambda entry: entry[1].last_used):
            if loaded_model.idle and pool.unload_idle_model(loaded_model.handle):
                self._coordinator.model_unloaded(
                    loaded_model.model, f"{model} needs its memory and {memory.free_mib} MiB was free"
                )
                return
