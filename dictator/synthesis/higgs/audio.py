"""Checks of the audio that Higgs TTS 3 returns."""

from __future__ import annotations

import io
import wave

from dictator.runtime.errors import ProcessingError

from . import SAMPLE_RATE_HZ
from .text import FRAMES_PER_SECOND

MAXIMUM_SILENCE_SECONDS = 2.0
SILENCE_LEVEL = 32768 * 10 ** (-50 / 20)
WINDOWS_PER_SECOND = 20
# The server can end the audio some frames before the token limit.
TOKEN_LIMIT_MARGIN = 16


def read_speech(content: bytes):
    """Return the samples of a 24 kHz mono 16-bit WAV file as 16-bit integers. Refuse each other format."""
    import numpy as np

    try:
        with wave.open(io.BytesIO(content)) as recording:
            audio_format = (recording.getframerate(), recording.getnchannels(), recording.getsampwidth())
            frame_count = recording.getnframes()
            frames = recording.readframes(frame_count)
    except (wave.Error, EOFError) as exc:
        raise _invalid_audio("the content is not a WAV file") from exc
    if audio_format != (SAMPLE_RATE_HZ, 1, 2):
        raise _invalid_audio(f"the sample rate, channels, and bytes per sample are {audio_format}")
    if not frames:
        raise _invalid_audio("the WAV file is empty")
    if len(frames) != frame_count * 2:
        raise _invalid_audio(f"the WAV file has {len(frames)} bytes of {frame_count * 2}")
    return np.frombuffer(frames, dtype="<i2")


def speech_defect(samples, token_limit: int) -> str | None:
    """Return the reason to refuse the speech, or None. The model can stay in silence after a sentence."""
    if len(samples) / SAMPLE_RATE_HZ * FRAMES_PER_SECOND >= token_limit - TOKEN_LIMIT_MARGIN:
        return "it reached the token limit"
    silence_seconds = longest_silence_seconds(samples)
    if silence_seconds > MAXIMUM_SILENCE_SECONDS:
        return f"it has {silence_seconds:.1f} s of silence"
    return None


def longest_silence_seconds(samples) -> float:
    """Return the longest time during which the level stays below -50 dBFS, in steps of 50 ms."""
    import numpy as np

    window = SAMPLE_RATE_HZ // WINDOWS_PER_SECOND
    windows = samples[: len(samples) // window * window].reshape(-1, window).astype(np.float64)
    quiet = np.sqrt(np.mean(windows**2, axis=1)) < SILENCE_LEVEL
    longest = current = 0
    for is_quiet in quiet:
        current = current + 1 if is_quiet else 0
        longest = max(longest, current)
    return longest / WINDOWS_PER_SECOND


def _invalid_audio(cause: str) -> ProcessingError:
    return ProcessingError("dictator.synthesis.higgs_tts3.audio_invalid", f"higgs_tts3 server gave invalid audio: {cause}")
