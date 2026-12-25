"""Pocket TTS backend: pinned files, model processes, and synthesis sessions."""

from __future__ import annotations

from collections import Counter
from functools import partial
import hashlib
import json
import logging
import multiprocessing
from pathlib import Path
import threading
import time
from typing import Callable, Sequence

from dictator.runtime.errors import CanceledError, DependencyError, ProcessingError
from dictator.runtime.gpu_memory import POCKET_TTS, GpuMemoryBusy, GpuMemoryCoordinator, LoadedModel
from dictator.synthesis.models import SynthesisChunk, SynthesisedAudioChunk, SynthesisEngine, SynthesisRequest
from dictator.synthesis.stop import StopCheck, never_stop

from . import SAMPLE_RATE_HZ
from .text import SEEDS, narrative_chunks
from .worker import FAILED, serve_language

CATALOG_PATH = Path(__file__).with_name("catalog.json")
REPLY_TIMEOUT_SECONDS = 120.0
STOP_CHECK_SECONDS = 0.2
STOP_TIMEOUT_SECONDS = 10.0


def verify_files(language: str, directory: Path) -> None:
    """Compare the installed files of one language with the catalog."""
    for name, pinned in json.loads(CATALOG_PATH.read_text(encoding="utf-8"))[language].items():
        path = directory / name
        if not path.is_file():
            raise DependencyError(
                "dictator.synthesis.pocket_tts.model_missing",
                f"pocket_tts file for language {language!r} is missing: {path}",
            )
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != pinned["sha256"]:
            raise DependencyError(
                "dictator.synthesis.pocket_tts.model_damaged",
                f"pocket_tts file for language {language!r} is damaged: {path}"
                f" has SHA-256 {digest}, expected {pinned['sha256']}",
            )


class PocketTTSWorker:
    """Parent side of one model process."""

    def __init__(self, language: str, directory: Path) -> None:
        context = multiprocessing.get_context("spawn")
        self.language = language
        self.last_used = time.monotonic()
        self._connection, remote = context.Pipe()
        self._process = context.Process(
            target=serve_language,
            args=(remote, language, str(directory)),
            name=f"dictator-pocket-tts-{language}",
            daemon=True,
        )
        self._process.start()
        remote.close()
        try:
            self.device = self._receive(
                "dictator.synthesis.pocket_tts.model_load_failed", "did not load", DependencyError
            )
        except BaseException:
            self.close()
            raise

    @property
    def alive(self) -> bool:
        return self._process.is_alive()

    def speak(self, text: str, seed: int):
        failure = ("dictator.synthesis.pocket_tts.generation_failed", "did not speak a chunk", ProcessingError)
        try:
            self._connection.send((text, seed))
        except OSError as exc:
            raise self._error(*failure, "the model process stopped") from exc
        return self._receive(*failure)

    def close(self) -> None:
        self._connection.close()
        self._process.terminate()
        self._process.join(STOP_TIMEOUT_SECONDS)
        if self._process.is_alive():
            self._process.kill()
            self._process.join()

    def _receive(self, code: str, action: str, error_type):
        try:
            if not self._connection.poll(REPLY_TIMEOUT_SECONDS):
                raise self._error(code, action, error_type, "the model process did not answer in time")
            status, value = self._connection.recv()
        except (EOFError, OSError) as exc:
            raise self._error(code, action, error_type, "the model process stopped") from exc
        if status == FAILED:
            raise self._error(code, action, error_type, value)
        return value

    def _error(self, code: str, action: str, error_type, cause: str):
        return error_type(code, f"pocket_tts for language {self.language!r} {action}: {cause}")


class PocketTTSSession:
    """Synthesis session for one language. Each chunk is an independent utterance."""

    def __init__(self, language: str, speak: Callable[[str, str], object], release: Callable[[], None]) -> None:
        self._language = language
        self._speak = speak
        self._release = release

    def build_chunks(self, text: str) -> Sequence[SynthesisChunk]:
        return narrative_chunks(self._language, text)

    def refine_chunk(self, chunk: SynthesisChunk) -> Sequence[SynthesisChunk]:
        return (chunk,)

    def synthesise_chunk(self, text: str) -> SynthesisedAudioChunk:
        samples = self._speak(self._language, text)
        return SynthesisedAudioChunk(
            samples=samples,
            sample_rate=SAMPLE_RATE_HZ,
            duration_seconds=len(samples) / SAMPLE_RATE_HZ,
        )

    def close(self) -> None:
        self._release()


class PocketTTSBackend:
    """Shares a limited number of model processes between requests.

    `max_workers` limits the models in memory and the chunks in progress. A
    request replaces the model of another language only when its own language has
    none, or when the other language has at least two processes more. Thus,
    languages in use at the same time keep their models, and a language that is
    no longer in use gives up its surplus processes.

    A session holds a lease on its language until it closes. The last process of a
    leased language does not stop, so a request does not lose its model between chunks.
    """

    engine = SynthesisEngine.POCKET_TTS

    def __init__(self, *, model_root: str, max_workers: int, gpu_memory: GpuMemoryCoordinator) -> None:
        self._model_root = model_root
        self._max_workers = max_workers
        self._gpu_memory = gpu_memory
        self._changed = threading.Condition()
        self._idle: list[PocketTTSWorker] = []
        self._busy: list[PocketTTSWorker] = []
        self._stopping: list[PocketTTSWorker] = []  # Processes that no chunk can use, until their end.
        self._leases: Counter[str] = Counter()  # Open sessions for each language.
        self._live: Counter[str] = Counter()  # Idle, busy, and starting processes for each language.
        self._waiting: dict[object, str] = {}  # The language of each waiting chunk, oldest first.
        self._refused: set[object] = set()  # Waiting chunks that can use only an existing process of their language.
        gpu_memory.add_pool(self)

    def open_session(self, request: SynthesisRequest, should_stop: StopCheck = never_stop) -> PocketTTSSession:
        language = request.language_code
        with self._gpu_memory.turn(should_stop), self._changed:
            self._leases[language] += 1
        return PocketTTSSession(
            language, partial(self.speak, should_stop=should_stop), partial(self._release_lease, language)
        )

    def loaded_models(self) -> Sequence[LoadedModel]:
        with self._changed:
            return tuple(
                LoadedModel(
                    POCKET_TTS, worker.last_used, idle=worker in self._idle and self._can_stop(worker), handle=worker
                )
                for worker in (*self._idle, *self._busy, *self._stopping)
            )

    def unload_idle_model(self, handle: object) -> bool:
        with self._changed:
            if handle not in self._idle or not self._can_stop(handle):
                return False
            self._idle.remove(handle)
        handle.close()
        self._release(handle.language, None)
        return True

    def speak(self, language: str, text: str, should_stop: StopCheck = never_stop):
        worker = self._acquire(language, should_stop)
        try:
            samples = worker.speak(text, SEEDS[language])
        except BaseException:
            with self._changed:
                self._busy.remove(worker)
                self._stopping.append(worker)
            self._close_worker(worker, "it did not speak a chunk")
            self._release(language, None)
            raise
        self._release(language, worker)
        return samples

    def _acquire(self, language: str, should_stop: StopCheck) -> PocketTTSWorker:
        chunk = object()
        try:
            while True:
                worker, only_process = self._reserve(chunk, language, should_stop)
                if worker is not None and worker.language == language:
                    return worker
                try:
                    if worker is not None:
                        self._close_worker(worker, "another language replaced it")
                    # A request with a process of its language does not wait for memory, because
                    # the memory can be in use by the request that will release that process.
                    return self._start_process(language, should_stop, wait=only_process)
                except GpuMemoryBusy:
                    self._release(language, None)
                    self._refused.add(chunk)
                except BaseException:
                    self._release(language, None)
                    raise
        finally:
            self._refused.discard(chunk)

    def _reserve(self, chunk: object, language: str, should_stop: StopCheck) -> tuple[PocketTTSWorker | None, bool]:
        """Wait for a process or for the right to start one. Also tell whether that is the only one of the language."""
        with self._changed:
            self._waiting[chunk] = language
            try:
                while self._next_chunk() is not chunk:
                    self._changed.wait(STOP_CHECK_SECONDS)
                    if should_stop():
                        raise CanceledError("dictator.synthesis.canceled", "speech synthesis was canceled")
                worker = self._usable_worker(language)
                if worker is not None:
                    self._idle.remove(worker)
                    if worker.language == language:
                        self._busy.append(worker)
                        return worker, False
                    self._stopping.append(worker)
                    self._live[worker.language] -= 1
                self._live[language] += 1
                return worker, self._live[language] == 1
            finally:
                del self._waiting[chunk]
                self._changed.notify_all()

    def _start_process(self, language: str, should_stop: StopCheck, *, wait: bool) -> PocketTTSWorker:
        with self._gpu_memory.turn(should_stop, wait=wait) as turn:
            turn.make_room(POCKET_TTS)
            worker = None
            try:
                worker = self._start(language)
                turn.loaded(POCKET_TTS)
            except BaseException:
                if worker is not None:
                    worker.close()
                self._gpu_memory.model_unloaded(POCKET_TTS, "its start failed")
                raise
            with self._changed:
                self._busy.append(worker)
            return worker

    def _close_worker(self, worker: PocketTTSWorker, reason: str) -> None:
        worker.close()
        self._gpu_memory.model_unloaded(POCKET_TTS, reason)
        with self._changed:
            self._stopping.remove(worker)

    def _next_chunk(self) -> object | None:
        """Return the oldest waiting chunk that can have a model process now."""
        for worker in [worker for worker in self._idle if not worker.alive]:
            worker.close()
            self._gpu_memory.model_unloaded(POCKET_TTS, "it ended without a request")
            self._idle.remove(worker)
            self._live[worker.language] -= 1
        for chunk, language in self._waiting.items():
            if chunk in self._refused and self._live[language]:
                if any(worker.language == language for worker in self._idle):
                    return chunk
            elif self._live.total() < self._max_workers or self._usable_worker(language) is not None:
                return chunk
        return None

    def _usable_worker(self, language: str) -> PocketTTSWorker | None:
        """Return an idle process to use or to replace. None with free capacity means a new process."""
        for worker in self._idle:
            if worker.language == language:
                return worker
        if self._live.total() < self._max_workers:
            return None
        stoppable = [worker for worker in self._idle if self._can_stop(worker)]
        replaceable = max(stoppable, key=lambda worker: self._live[worker.language], default=None)
        if replaceable is None or (self._live[language] and self._live[replaceable.language] < self._live[language] + 2):
            return None
        return replaceable

    def _release(self, language: str, worker: PocketTTSWorker | None) -> None:
        with self._changed:
            if worker is None:
                self._live[language] -= 1
            else:
                worker.last_used = time.monotonic()
                self._busy.remove(worker)
                self._idle.append(worker)
            self._changed.notify_all()

    def _release_lease(self, language: str) -> None:
        with self._changed:
            self._leases[language] -= 1
            self._changed.notify_all()

    def _can_stop(self, worker: PocketTTSWorker) -> bool:
        """Tell whether an idle process can stop. An open session keeps one process of its language."""
        language = worker.language
        return not self._leases[language] or any(
            other.language == language for other in (*self._idle, *self._busy) if other is not worker
        )

    def _close_idle(self) -> None:
        with self._changed:
            for worker in tuple(self._idle):
                if self._can_stop(worker):
                    worker.close()
                    self._gpu_memory.model_unloaded(POCKET_TTS, "another process could not load")
                    self._idle.remove(worker)
                    self._live[worker.language] -= 1
            self._changed.notify_all()

    def _start(self, language: str) -> PocketTTSWorker:
        if not self._model_root:
            raise DependencyError(
                "dictator.synthesis.pocket_tts.model_missing",
                f"pocket_tts files for language {language!r} are missing: DICTATOR_MODEL_ROOT is not set",
            )
        started = time.monotonic()
        directory = Path(self._model_root) / language
        verify_files(language, directory)
        try:
            worker = PocketTTSWorker(language, directory)
        except DependencyError:
            self._close_idle()  # The idle models can hold the GPU memory that the next load needs.
            raise
        seconds = time.monotonic() - started
        logging.info("loaded pocket_tts for language %s on %s in %.1f s", language, worker.device, seconds)
        return worker
