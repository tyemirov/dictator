"""Shares the models of the main process between requests and unloads them for a different model.

A request has a lease only while a model does its work. Thus, a request never keeps one model
while it waits for a different one, and two requests cannot wait for each other. One model serves
one request at a time, because the memory table contains the memory of one request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import gc
import threading
import time
import traceback
from typing import Callable, Hashable, Sequence, TypeVar

from .cancellation import StopCheck, cancellable_lock
from .gpu_memory import GpuMemoryCoordinator, LoadedModel, release_unused_gpu_memory

Model = TypeVar("Model")
Result = TypeVar("Result")


@dataclass
class _SharedModel:
    """One loaded model and the number of requests that use it or wait for it."""

    name: str
    model: object
    last_used: float
    leases: int = 0
    work: threading.Lock = field(default_factory=threading.Lock)


def _release_error_references(error: BaseException) -> None:
    """Clear the local variables of the failed calls. The error keeps them, and they can contain tensors."""
    errors, cleared = [error], set()
    while errors:
        current = errors.pop()
        cleared.add(id(current))
        traceback.clear_frames(current.__traceback__)
        errors.extend(
            cause for cause in (current.__cause__, current.__context__) if cause is not None and id(cause) not in cleared
        )
    # The modules of a model refer to each other, so only the garbage collector releases their tensors.
    gc.collect()


class MainProcessModels:
    """Loads each model for its first request and keeps it until a different model needs its GPU memory."""

    def __init__(
        self,
        gpu_memory: GpuMemoryCoordinator,
        *,
        release_memory: Callable[[], None] = release_unused_gpu_memory,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._gpu_memory = gpu_memory
        self._release_memory = release_memory
        self._clock = clock
        self._state = threading.Lock()
        self._models: dict[Hashable, _SharedModel] = {}
        gpu_memory.add_pool(self)

    def run(
        self,
        key: Hashable,
        name: str,
        load: Callable[[], Model],
        work: Callable[[Model], Result],
        should_stop: StopCheck,
    ) -> Result:
        """Do the work with the model of the key. `name` is its name in the memory table."""
        shared_model = self._lease(key, name, load, should_stop)
        try:
            with cancellable_lock(shared_model.work, should_stop):
                try:
                    return work(shared_model.model)
                except BaseException as error:
                    _release_error_references(error)
                    raise
                finally:
                    self._release_memory()
        finally:
            with self._state:
                shared_model.leases -= 1
                shared_model.last_used = self._clock()

    def loaded_models(self) -> Sequence[LoadedModel]:
        with self._state:
            return tuple(
                LoadedModel(shared_model.name, shared_model.last_used, idle=not shared_model.leases, handle=key)
                for key, shared_model in self._models.items()
            )

    def unload_idle_model(self, handle: Hashable) -> bool:
        with self._state:
            if self._models[handle].leases:
                return False
            # A request that just ended can still refer to the shared model, so remove the model from it.
            self._models.pop(handle).model = None
        gc.collect()
        self._release_memory()
        return True

    def _lease(self, key: Hashable, name: str, load: Callable[[], object], should_stop: StopCheck) -> _SharedModel:
        with self._gpu_memory.turn(should_stop) as turn:
            with self._state:
                shared_model = self._models.get(key)
                if shared_model is not None:
                    shared_model.leases += 1
                    return shared_model
            turn.make_room(name)
            model = None
            try:
                model = load()
                turn.loaded(name)
            except BaseException as error:
                model = None
                _release_error_references(error)
                self._release_memory()
                raise
            shared_model = _SharedModel(name, model, self._clock(), leases=1)
            with self._state:
                self._models[key] = shared_model
            return shared_model
