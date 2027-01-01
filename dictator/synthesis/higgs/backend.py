"""Higgs TTS 3 backend: one shared model server and a synthesis session for each request."""

from __future__ import annotations

import base64
from concurrent.futures import Future, wait
from functools import partial
import io
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
import wave
from typing import Callable, Protocol, Sequence

from dictator.runtime.cancellation import STOP_CHECK_SECONDS, cancellable_lock
from dictator.runtime.errors import CanceledError, ProcessingError, ValidationError
from dictator.runtime.gpu_memory import HIGGS_TTS3, GpuMemoryCoordinator, LoadedModel, Turn
from dictator.synthesis.models import (
    SynthesisChunk, SynthesisedAudioChunk, SynthesisEngine, SynthesisRequest, SynthesisTextFormat,
)
from dictator.synthesis.stop import StopCheck, never_stop

from . import MODEL_NAME, SAMPLE_RATE_HZ
from .audio import read_speech, speech_defect
from .controls import controlled_chunks, require_plain, spoken_words
from .files import model_files, verify_model_files
from .server import HiggsServer, server_command, server_environment
from .text import pack_chunks, token_limit

# At the temperature of 0.8 in the Boson examples, the model frequently stays in silence after a sentence.
SAMPLING = {"temperature": 1.0, "top_k": 50}
FIRST_SEED = 626
SPEECH_ATTEMPTS = 4
# The GPU memory of the server increases with the reference, and the memory requirement is measured at this duration.
MAXIMUM_REFERENCE_SECONDS = 30
# After references that end 0.2 s after the last word, the model started 11 of 20 chunks in the middle of a sound and
# lost the first word of 5 chunks. With this added silence, it started all 20 chunks correctly (B004).
REFERENCE_END_SILENCE_SECONDS = 0.5


class SpeechServer(Protocol):
    """The running model server that the backend uses."""

    @property
    def alive(self) -> bool:
        ...

    def speak(self, body: dict[str, object], should_stop: StopCheck) -> bytes:
        ...

    def close(self) -> None:
        ...


def start_server(executable: Path, model_directory: Path, cache_directory: Path, kv_cache_size: str) -> HiggsServer:
    """Verify the model files and start the model server."""
    verify_model_files(model_directory, model_files())
    cache_directory.mkdir(parents=True, exist_ok=True)
    return HiggsServer(
        server_command(executable, model_directory, kv_cache_size),
        server_environment(executable, cache_directory, os.environ),
    )


def reference_data_url(path: Path) -> str:
    """Convert the reference audio to 24 kHz mono WAV and add silence to its end.

    The server gets no access to the artifact file.
    """
    import ffmpeg

    from dictator.audio.ffmpeg_ops import audio_to_wav

    with tempfile.TemporaryDirectory(prefix="dictator_higgs_") as directory:
        wav_path = Path(directory) / "reference.wav"
        try:
            audio_to_wav(path, wav_path, target_sample_rate=SAMPLE_RATE_HZ)
        except ffmpeg.Error as exc:
            raise ValidationError(
                "dictator.synthesis.higgs_tts3.reference_audio_invalid",
                "higgs_tts3 cannot read the reference audio of speaker_artifact_id",
            ) from exc
        with wave.open(str(wav_path)) as recording:
            audio_format = recording.getparams()
            if not audio_format.nframes:
                raise ValidationError(
                    "dictator.synthesis.higgs_tts3.reference_audio_invalid",
                    "the reference audio of speaker_artifact_id contains no audio",
                )
            seconds = audio_format.nframes / audio_format.framerate
            if seconds > MAXIMUM_REFERENCE_SECONDS:
                raise ValidationError(
                    "dictator.synthesis.higgs_tts3.reference_audio_too_long",
                    f"the reference audio of speaker_artifact_id has {seconds:.1f} s, "
                    f"and higgs_tts3 accepts a maximum of {MAXIMUM_REFERENCE_SECONDS} s",
                )
            speech = recording.readframes(audio_format.nframes)
    silence = bytes(int(audio_format.framerate * REFERENCE_END_SILENCE_SECONDS) * audio_format.sampwidth)
    reference = io.BytesIO()
    with wave.open(reference, "wb") as recording:
        recording.setparams(audio_format)
        recording.writeframes(speech + silence)
    return "data:audio/wav;base64," + base64.b64encode(reference.getvalue()).decode()


class HiggsTTS3Session:
    """Synthesis session of one request. It holds a lease on the model server until `close`."""

    def __init__(
        self,
        *,
        language: str,
        reference_audio: str,
        reference_text: str,
        speak: Callable[[dict[str, object]], bytes],
        release: Callable[[], None],
        text_format: SynthesisTextFormat = SynthesisTextFormat.AUTO,
    ) -> None:
        self._language = language
        self._reference_audio = reference_audio
        self._reference_text = reference_text
        self._speak = speak
        self._release = release
        self._controlled = text_format == SynthesisTextFormat.HIGGS_CONTROL_TOKENS

    def build_chunks(self, text: str) -> Sequence[SynthesisChunk]:
        if self._controlled:
            return controlled_chunks(self._language, text)
        return pack_chunks(self._language, text)

    def refine_chunk(self, chunk: SynthesisChunk) -> Sequence[SynthesisChunk]:
        if len(chunk.units) <= 1:
            return (chunk,)
        midpoint = len(chunk.units) // 2
        return (
            SynthesisChunk.from_units(chunk.units[:midpoint]),
            SynthesisChunk.from_units(chunk.units[midpoint:]),
        )

    def synthesise_chunk(self, text: str) -> SynthesisedAudioChunk:
        import numpy as np

        spoken_text = " ".join(text.split())
        if not self._controlled:
            require_plain("text", spoken_text)
        limit = token_limit(self._language, spoken_words(spoken_text) if self._controlled else spoken_text)
        for seed in range(FIRST_SEED, FIRST_SEED + SPEECH_ATTEMPTS):
            samples = read_speech(
                self._speak(
                    {
                        "model": MODEL_NAME,
                        "input": spoken_text,
                        "ref_audio": self._reference_audio,
                        "ref_text": self._reference_text,
                        "response_format": "wav",
                        "max_new_tokens": limit,
                        "seed": seed,
                        **SAMPLING,
                    }
                )
            )
            defect = speech_defect(samples, limit)
            if defect is None:
                return SynthesisedAudioChunk(
                    samples=samples.astype(np.float32) / 32768.0,
                    sample_rate=SAMPLE_RATE_HZ,
                    duration_seconds=len(samples) / SAMPLE_RATE_HZ,
                )
            logging.warning("higgs_tts3 speech for %d characters refused with seed %d: %s", len(spoken_text), seed, defect)
        raise ProcessingError(
            "dictator.synthesis.higgs_tts3.speech_incomplete",
            f"higgs_tts3 did not speak a chunk completely in {SPEECH_ATTEMPTS} attempts",
        )

    def close(self) -> None:
        self._release()


class HiggsTTS3Backend:
    """Shares one model server between requests.

    A request holds a lease from its session start to its session end. The coordinator can stop
    the server only while no request has a lease. The server speaks one chunk at a time.
    """

    engine = SynthesisEngine.HIGGS_TTS3

    def __init__(
        self,
        *,
        check_files: Callable[[], None],
        start: Callable[[], SpeechServer],
        gpu_memory: GpuMemoryCoordinator,
    ) -> None:
        self._check_files = check_files
        self._start = start
        self._gpu_memory = gpu_memory
        self._state = threading.Lock()
        self._speech = threading.Lock()
        self._server: SpeechServer | None = None
        self._leases = 0
        self._last_used = time.monotonic()
        gpu_memory.add_pool(self)

    def open_session(self, request: SynthesisRequest, should_stop: StopCheck = never_stop) -> HiggsTTS3Session:
        require_plain("speaker_transcript_text", request.speaker_transcript_text)
        reference_audio = reference_data_url(request.speaker_wav)
        server = self._lease_server(should_stop)
        return HiggsTTS3Session(
            language=request.language_code,
            reference_audio=reference_audio,
            reference_text=" ".join(request.speaker_transcript_text.split()),
            speak=partial(self._speak, server, should_stop),
            release=self._release_lease,
            text_format=request.text_format,
        )

    def loaded_models(self) -> Sequence[LoadedModel]:
        with self._state:
            if self._server is None:
                return ()
            return (LoadedModel(HIGGS_TTS3, self._last_used, idle=self._leases == 0, handle=self._server),)

    def unload_idle_model(self, handle: object) -> bool:
        with self._state:
            if self._leases or self._server is not handle:
                return False
        # A new lease needs a turn, and the caller has it. Thus, no request can take the server now.
        handle.close()
        with self._state:
            self._server = None
        return True

    def _speak(self, server: SpeechServer, should_stop: StopCheck, body: dict[str, object]) -> bytes:
        with cancellable_lock(self._speech, should_stop):
            if not server.alive:
                raise ProcessingError(
                    "dictator.synthesis.higgs_tts3.server_stopped", "higgs_tts3 server stopped during the request"
                )
            return server.speak(body, should_stop)

    def _lease_server(self, should_stop: StopCheck) -> SpeechServer:
        turn = self._gpu_memory.turn(should_stop)
        with self._state:
            self._leases += 1
            server = self._server
        try:
            if server is not None and server.alive:
                turn.end()
                return server
            try:
                if server is not None:
                    server.close()  # The children of a stopped server can hold GPU memory.
                    self._gpu_memory.model_unloaded(HIGGS_TTS3, "it stopped during a request")
                    with self._state:
                        self._server = None
                self._check_files()
                turn.make_room(HIGGS_TTS3)
            except BaseException:
                turn.end()
                raise
            return self._wait_for_start(self._start_in_background(turn), should_stop)
        except BaseException:
            self._release_lease()
            raise

    def _start_in_background(self, turn: Turn) -> Future[SpeechServer]:
        """Start the server for all requests. The start continues after a cancellation, so that a retry can use it."""
        started: Future[SpeechServer] = Future()

        def start() -> None:
            try:
                with turn:
                    try:
                        server = self._start()
                    except BaseException:
                        self._gpu_memory.model_unloaded(HIGGS_TTS3, "its start failed")
                        raise
                    with self._state:
                        self._server = server
                        self._last_used = time.monotonic()
                    turn.loaded(HIGGS_TTS3)
            except BaseException as exc:
                started.set_exception(exc)
            else:
                started.set_result(server)

        threading.Thread(target=start, name="dictator-higgs-start", daemon=True).start()
        return started

    def _wait_for_start(self, started: Future[SpeechServer], should_stop: StopCheck) -> SpeechServer:
        while not wait((started,), STOP_CHECK_SECONDS).done:
            if should_stop():
                raise CanceledError("dictator.synthesis.canceled", "speech synthesis was canceled")
        return started.result()

    def _release_lease(self) -> None:
        with self._state:
            self._leases -= 1
            self._last_used = time.monotonic()
