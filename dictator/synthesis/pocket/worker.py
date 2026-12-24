"""Model process for one Pocket TTS language.

`pocket_tts` is not thread-safe and draws its noise from the process-wide torch
generator. A separate process keeps the seed, the audio, and the torch settings
of one utterance apart from other requests and from the other Dictator models.
"""

from __future__ import annotations

import os
from pathlib import Path
import signal
import struct
import threading

from .stress import STRESS_DIRECTORY, RussianStress, StressDictionary, load_ruaccent
from .text import DECODE_STEPS

PACKAGE_CONFIGS = {"en": "english", "fr": "french", "es": "spanish"}
READY = "ready"
AUDIO = "audio"
FAILED = "failed"

_LAYERS = 6
_HEADS = 16
_HEAD_WIDTH = 64
_VOCABULARY = 4000
_TIME_EMBEDDING = 512


class VoiceFile:
    """Narrator state and stress dictionary from a TellTale F041 voice file."""

    def __init__(self, language: str, path: Path) -> None:
        self._data = path.read_bytes()
        self._offset = 0
        if self._string() != f"TellTale/Pocket/1/{language}":
            raise ValueError(f"{path.name} is not a voice file for {language}")
        self._number()  # The size of the model file.
        for _ in range(self._number()):
            self._string()
            self._skip(12)  # The position of one tensor for the TellTale engine.
        self._skip(4 * _TIME_EMBEDDING)
        self.frames = self._number()
        self.layers = [self._layer() for _ in range(_LAYERS)]
        for _ in range(_VOCABULARY):
            self._string()
            self._skip(4)
        self.stress = self._array("<u4", self._number()).tolist() if language == "ru" else None
        if self._offset != len(self._data):
            raise ValueError(f"{path.name} has unexpected data after the voice")

    def _skip(self, size: int) -> int:
        start = self._offset
        self._offset += size
        return start

    def _number(self) -> int:
        return struct.unpack_from("<I", self._data, self._skip(4))[0]

    def _string(self) -> str:
        size = self._number()
        start = self._skip(size)
        return self._data[start : start + size].decode()

    def _array(self, dtype: str, count: int):
        import numpy as np

        return np.frombuffer(self._data, dtype, count, self._skip(4 * count))

    def _layer(self):
        values = self._array("<f4", 2 * self.frames * _HEADS * _HEAD_WIDTH)
        return values.reshape(2, 1, self.frames, _HEADS, _HEAD_WIDTH).copy()

    def model_state(self, device: str):
        """Return the state that `pocket_tts` makes from the reference recording."""
        import torch

        state = {
            f"transformer.layers.{index}.self_attn": {
                "cache": torch.from_numpy(layer),
                "offset": torch.tensor([self.frames]),
                "pad": torch.zeros(1, dtype=torch.long),
            }
            for index, layer in enumerate(self.layers)
        }
        return {name: {key: value.to(device) for key, value in layer.items()} for name, layer in state.items()}


class Narrator:
    """One loaded language model with the narrator voice."""

    def __init__(self, language: str, directory: Path, device: str) -> None:
        import pocket_tts
        import torch
        import yaml

        # Speech that never ends is an error. Without this setting the package only logs a warning.
        os.environ["KPOCKET_TTS_ERROR_WITHOUT_EOS"] = "1"
        torch.set_num_threads(1)  # More threads do not make this small model faster.
        if language in PACKAGE_CONFIGS:
            source = Path(pocket_tts.__file__).parent / "config" / f"{PACKAGE_CONFIGS[language]}.yaml"
            tokenizer = "tokenizer.json"
        else:
            source = directory / "config.yaml"
            tokenizer = "tokenizer.model"
        config = yaml.safe_load(source.read_text(encoding="utf-8"))
        config["weights_path"] = str(directory / "model.safetensors")
        config.pop("weights_path_without_voice_cloning", None)
        config["flow_lm"]["lookup_table"]["tokenizer_path"] = str(directory / tokenizer)
        self._model = _load_model(
            pocket_tts, yaml.safe_dump(config, allow_unicode=True), DECODE_STEPS[language]
        )
        self._model.to(device)
        voice = VoiceFile(language, directory / "voice.bin")
        self._state = voice.model_state(device)
        self._stress = (
            RussianStress(StressDictionary(voice.stress), load_ruaccent(directory / STRESS_DIRECTORY))
            if voice.stress is not None
            else None
        )

    def speak(self, text: str, seed: int):
        """Return the samples for one utterance. The text goes to the model without other changes."""
        import torch

        if self._stress is not None:
            text = self._stress.mark(text)
        # The seeds were selected by ear. Those takes start after two latents of
        # noise, and the package draws one for the text, so draw the other one here.
        torch.manual_seed(seed)
        torch.randn(self._model.flow_lm.ldim)
        frames = self._model._generate_audio_stream_short_text(
            model_state=self._state,
            text_to_generate=text,
            frames_after_eos=5 if len(text.split()) <= 4 else 3,
            copy_state=True,
            stop=threading.Event(),
        )
        return torch.cat(list(frames)).cpu().numpy()


def _load_model(pocket_tts, config: str, decode_steps: int):
    import tempfile

    with tempfile.TemporaryDirectory(prefix="dictator_pocket_tts_") as directory:
        path = Path(directory) / "config.yaml"
        path.write_text(config, encoding="utf-8")
        return pocket_tts.TTSModel.load_model(config=path, sampler_decode_steps=decode_steps)


def draw_noise_on_the_cpu() -> None:
    """Make the noise of this process independent of the device of the model.

    `pocket_tts` draws noise on the device of the model. The generator of a GPU gives
    other values for the same seed, and the seeds were selected with the CPU values.
    """
    import torch

    @torch.no_grad()
    def normal_(noise, mean: float = 0.0, std: float = 1.0):
        return noise.copy_(torch.empty(noise.shape, dtype=noise.dtype).normal_(mean, std))

    torch.nn.init.normal_ = normal_


def serve_language(connection, language: str, directory: str) -> None:
    """Load one language, then speak each utterance until the parent process closes the connection."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        import torch

        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        draw_noise_on_the_cpu()
        narrator = Narrator(language, Path(directory), device)
    except Exception as exc:
        connection.send((FAILED, f"{type(exc).__name__}: {exc}"))
        return
    try:
        connection.send((READY, device))
        while True:
            connection.send(_utterance(narrator, *connection.recv()))
    except (EOFError, OSError):
        return  # The parent process closed the connection or stopped.


def _utterance(narrator: Narrator, text: str, seed: int) -> tuple[str, object]:
    try:
        return AUDIO, narrator.speak(text, seed)
    except Exception as exc:
        # The message of the exception can contain the text of the user.
        return FAILED, type(exc).__name__
