"""Long-lived model/runtime registry for speech execution services."""

from __future__ import annotations

import threading
from typing import Callable

from dictator.synthesis.config import SynthesisConfig

from .cancellation import request_stop_check
from .gpu_memory import PYANNOTE, GpuMemoryConfig, GpuMemoryCoordinator, whisper_model_name
from .main_process_models import MainProcessModels


class SharedWhisperModel:
    """A Whisper model that is in memory while it transcribes. Between requests, it can unload."""

    def __init__(self, models: MainProcessModels, model_size: str) -> None:
        self._models = models
        self._model_size = model_size

    def transcribe(self, samples: object, **options: object) -> dict[str, object]:
        from dictator.transcription.service import load_whisper_model

        return self._models.run(
            ("whisper", self._model_size),
            whisper_model_name(self._model_size),
            lambda: load_whisper_model(self._model_size),
            lambda model: model.transcribe(samples, **options),
            request_stop_check(),
        )


class SharedDiarizationPipeline:
    """The pyannote pipeline, which is in memory while it finds the speakers. Between requests, it can unload."""

    def __init__(self, models: MainProcessModels) -> None:
        self._models = models

    def __call__(self, audio: object) -> object:
        from dictator.extraction.service import load_diarization_pipeline

        return self._models.run(
            PYANNOTE, PYANNOTE, load_diarization_pipeline, lambda pipeline: pipeline(audio), request_stop_check()
        )


class SpeechExecutionRuntime:
    """Caches heavyweight models and adapters across requests."""

    def __init__(
        self,
        *,
        synthesis_config: SynthesisConfig | None = None,
        gpu_memory_config: GpuMemoryConfig | None = None,
    ) -> None:
        self._gpu_memory = GpuMemoryCoordinator(gpu_memory_config or GpuMemoryConfig())
        self._main_process_models = MainProcessModels(self._gpu_memory)
        self._lock = threading.Lock()
        self._transcription_service: object | None = None
        self._synthesis_config = synthesis_config or SynthesisConfig.from_env()
        self._synthesis_service: object | None = None

    def get_whisper_model(self, model_size: str) -> SharedWhisperModel:
        return SharedWhisperModel(self._main_process_models, model_size)

    def get_transcription_service(self):
        from dictator.transcription.service import TranscriptionService

        with self._lock:
            if self._transcription_service is None:
                self._transcription_service = TranscriptionService(
                    model_loader=self.get_whisper_model,
                )
            return self._transcription_service

    def get_diarization_pipeline(self) -> SharedDiarizationPipeline:
        from dictator.extraction.service import require_diarization_token

        # The pipeline loads after the transcription, so report a missing token before that work.
        require_diarization_token()
        return SharedDiarizationPipeline(self._main_process_models)

    def get_synthesis_service(self):
        from dictator.synthesis.service import SpeechSynthesisService, build_synthesis_backends

        with self._lock:
            if self._synthesis_service is None:
                self._synthesis_service = SpeechSynthesisService(
                    backends=build_synthesis_backends(self._synthesis_config, self._gpu_memory)
                )
            return self._synthesis_service

    def get_alignment_service(self):
        from dictator.alignment.service import AlignmentService
        from dictator.alignment.whisperx_backend import WhisperXAlignmentBackend

        return AlignmentService(backend=WhisperXAlignmentBackend(self._run_alignment_model))

    def _run_alignment_model(
        self, language: str, device: str, load: Callable[[], object], work: Callable[[object], object]
    ) -> object:
        from dictator.alignment.whisperx_backend import whisperx_model_name

        return self._main_process_models.run(
            ("whisperx", language, device), whisperx_model_name(language), load, work, request_stop_check()
        )

    def get_diarization_service(self):
        from dictator.diarization.service import DiarizationService

        return DiarizationService(
            transcription_service=self.get_transcription_service(),
            diarization_pipeline_loader=self.get_diarization_pipeline,
        )

    def get_subtitle_service(self):
        from dictator.subtitles.service import SubtitleService

        return SubtitleService(
            transcription_service=self.get_transcription_service(),
            alignment_service=self.get_alignment_service(),
        )

    def get_reference_extraction_service(self):
        from dictator.extraction.service import ReferenceExtractionService

        return ReferenceExtractionService()
