"""A controlled GPU and controlled model processes for the GPU memory tests."""

from __future__ import annotations

import threading
import time

from dictator.runtime.gpu_memory import (
    HIGGS_TTS3,
    POCKET_TTS,
    SILERO_RU,
    GpuMemory,
    GpuMemoryConfig,
    GpuMemoryCoordinator,
    LoadedModel,
)

TOTAL_MIB = 24_000
WHISPERX = "whisperx/base"
REQUIREMENTS_MIB = {HIGGS_TTS3: 14_000, POCKET_TTS: 1_000, SILERO_RU: 500, WHISPERX: 2_000, "whisper/large-v3": 9_000}


class FakeGpu:
    """Free memory that the tests change. The coordinator reads it."""

    def __init__(self, free_mib=TOTAL_MIB):
        self.free_mib = free_mib

    def read(self):
        return GpuMemory(free_mib=self.free_mib, total_mib=TOTAL_MIB)

    def coordinator(self, **requirements):
        return GpuMemoryCoordinator(
            GpuMemoryConfig(reserve_mib=500, requirements_mib={**REQUIREMENTS_MIB, **requirements}), read_memory=self.read
        )


class FakePool:
    """Model processes that give their memory back when they stop."""

    def __init__(self, gpu, model=HIGGS_TTS3):
        self.gpu = gpu
        self.model = model
        self.running = {}
        self.stopped = []

    def add(self, name, last_used, idle=True):
        self.running[name] = (last_used, idle)
        self.gpu.free_mib -= REQUIREMENTS_MIB[self.model]

    def loaded_models(self):
        return [LoadedModel(self.model, last_used, idle, name) for name, (last_used, idle) in self.running.items()]

    def unload_idle_model(self, process):
        if not self.running[process][1]:
            return False
        del self.running[process]
        self.stopped.append(process)
        self.gpu.free_mib += REQUIREMENTS_MIB[self.model]
        return True


def wait_until(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the condition did not become true")
        time.sleep(0.005)


class Background(threading.Thread):
    """Run a function in a thread and keep its result or its error."""

    def __init__(self, function, *arguments):
        super().__init__(daemon=True)
        self.function, self.arguments = function, arguments
        self.result = self.error = None
        self.start()

    def run(self):
        try:
            self.result = self.function(*self.arguments)
        except BaseException as exc:
            self.error = exc

    def finish(self, seconds=5.0):
        self.join(seconds)
        if self.is_alive():
            raise AssertionError("the thread did not finish")
        if self.error is not None:
            raise self.error
        return self.result
