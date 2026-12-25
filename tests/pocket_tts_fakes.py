"""Pocket TTS test doubles and the passages of the TellTale F041 trials."""

import json
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np

from dictator.runtime.gpu_memory import GpuMemoryConfig, GpuMemoryCoordinator
from dictator.synthesis.pocket import LANGUAGES, backend


def _is_stub(name):
    return name in sys.modules and getattr(sys.modules[name], "__spec__", None) is None


def _load_real_packages():
    """Import the packages that other test modules replace with stubs for the whole process."""
    names = ("ffmpeg", "soundfile", "torch")
    # `ruaccent` imports `transformers`, which examines the installed `librosa`.
    stubs = {name: sys.modules.pop(name) for name in (*names, "librosa") if _is_stub(name)}
    import ffmpeg  # noqa: F401
    import pocket_tts  # noqa: F401
    import ruaccent  # noqa: F401
    import soundfile  # noqa: F401
    import torch  # noqa: F401

    from dictator.audio import ffmpeg_ops

    packages = {name: sys.modules[name] for name in names} | {"dictator.audio.ffmpeg_ops": ffmpeg_ops}
    sys.modules.update(stubs)
    return packages


REAL_PACKAGES = _load_real_packages()


def use_real_packages(test_case):
    """Give one test class the real audio packages."""
    for patcher in (
        patch.dict(sys.modules, REAL_PACKAGES),
        patch.object(REAL_PACKAGES["dictator.audio.ffmpeg_ops"], "ffmpeg", REAL_PACKAGES["ffmpeg"]),
    ):
        patcher.start()
        test_case.addClassCleanup(patcher.stop)

PASSAGES = json.loads(Path(__file__).with_name("pocket_tts_passages.json").read_text(encoding="utf-8"))


def coordinator_without_gpu():
    return GpuMemoryCoordinator(GpuMemoryConfig(reserve_mib=0), read_memory=lambda: None)


class FakeWorker:
    """Speaks a tone that depends on the language and the text, for one tenth of a second per word."""

    def __init__(self, language):
        self.language = language
        self.device = "cuda:0"
        self.spoken = []
        self.alive = True
        self.closed = False
        self.error = None
        self.last_used = 0.0

    def speak(self, text, seed):
        self.spoken.append((text, seed))
        if self.error is not None:
            raise self.error
        frames = 2400 * len(text.split())
        return np.sin(np.arange(frames) * (0.02 + LANGUAGES.index(self.language) / 50 + len(text) / 50000)).astype("float32") / 2

    def close(self):
        self.closed = True


class FakePocketBackend(backend.PocketTTSBackend):
    """The real pool with model processes that need no model."""

    def __init__(self, max_workers=4, gpu_memory=None):
        super().__init__(
            model_root="/models", max_workers=max_workers, gpu_memory=gpu_memory or coordinator_without_gpu()
        )
        self.workers = []
        self.load_error = None

    def _start(self, language):
        if self.load_error is not None:
            raise self.load_error
        self.workers.append(FakeWorker(language))
        return self.workers[-1]
