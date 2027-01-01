"""Shared synthesis request preparation and execution workflow."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

from dictator.runtime import CanceledError, ValidationError
from dictator.storage import ArtifactAudioMetadata, ArtifactRecord, LocalArtifactStore

from .higgs import LANGUAGES as HIGGS_TTS3_LANGUAGES
from .higgs.controls import controlled_chunks, reject_control_tokens, require_plain
from .models import (
    DEFAULT_SYNTHESIS_AUDIO_FORMAT,
    SILERO_RU_SYNTHESIS_AUDIO_FORMAT,
    SynthesisAudioFormat,
    SynthesisEngine,
    SynthesisRequest,
    SynthesisTextFormat,
)
from .pocket import LANGUAGES as POCKET_TTS_LANGUAGES
from .pocket import NARRATOR
from .pocket.text import has_speech
from .stop import StopCheck, never_stop
from .text import base_language_code, looks_like_ssml


@dataclass(frozen=True)
class PreparedSynthesisRequest:
    """Validated synthesis request resolved against stored artifacts."""

    speaker_record: ArtifactRecord | None
    synthesis_request: SynthesisRequest
    include_timeline: bool
    audio_format: SynthesisAudioFormat = DEFAULT_SYNTHESIS_AUDIO_FORMAT


@dataclass(frozen=True)
class SynthesisExecutionOutcome:
    """Stored artifacts and metadata produced by a synthesis execution."""

    audio_record: ArtifactRecord
    audio_duration_seconds: float
    audio_format: SynthesisAudioFormat
    chunk_count: int
    timeline_artifact_id: str | None
    timeline_segments: tuple[dict[str, float | str], ...]

    def discard(self, artifact_store: LocalArtifactStore) -> None:
        """Remove the artifacts of a result that the client does not get."""
        for artifact_id in filter(None, (self.audio_record.artifact_id, self.timeline_artifact_id)):
            artifact_store.delete_artifact(artifact_id)


def _resolve_pocket_tts_language(
    *,
    language_code: str,
    speaker_artifact_id: str,
    speaker_transcript_text: str | None,
    preset_speaker: str | None,
    text_format: SynthesisTextFormat,
) -> str:
    """Check the options of a Pocket TTS request and return its base language."""
    language = base_language_code(language_code)
    if language not in POCKET_TTS_LANGUAGES:
        raise ValidationError(
            "dictator.synthesis.pocket_tts.language_unsupported",
            f"pocket_tts requires a language_code of {', '.join(POCKET_TTS_LANGUAGES)}; got {language_code!r}",
        )
    if speaker_artifact_id or speaker_transcript_text:
        raise ValidationError(
            "dictator.synthesis.pocket_tts.reference_unsupported",
            "pocket_tts does not accept speaker_artifact_id or speaker_transcript_text",
        )
    if preset_speaker not in (None, NARRATOR):
        raise ValidationError(
            "dictator.synthesis.pocket_tts.speaker_unsupported",
            f"pocket_tts preset_speaker must be {NARRATOR!r}",
        )
    if text_format == SynthesisTextFormat.SSML:
        raise _pocket_tts_ssml_error()
    return language


def _pocket_tts_ssml_error() -> ValidationError:
    return ValidationError("dictator.synthesis.pocket_tts.ssml_unsupported", "pocket_tts accepts plain text only")


def resolve_higgs_tts3_language(language_code: str) -> str:
    """Return the base language of a Higgs TTS 3 request. English is the default."""
    language = base_language_code(language_code) or "en"
    if language not in HIGGS_TTS3_LANGUAGES:
        raise ValidationError(
            "dictator.synthesis.higgs_tts3.language_unsupported",
            f"higgs_tts3 synthesis does not support language_code={language_code!r}",
        )
    return language


def check_higgs_tts3_transcript(speaker_transcript_text: str | None) -> None:
    if not (speaker_transcript_text or "").strip():
        raise ValidationError(
            "dictator.synthesis.higgs_tts3.reference_text_required",
            "speaker_transcript_text is required for higgs_tts3 synthesis",
        )
    require_plain("speaker_transcript_text", speaker_transcript_text)


def check_higgs_tts3_text(
    text: str, text_format: SynthesisTextFormat = SynthesisTextFormat.AUTO, language: str = "en",
) -> None:
    if text_format == SynthesisTextFormat.HIGGS_CONTROL_TOKENS:
        controlled_chunks(language, text)
        return
    require_plain("text", text)
    _require_speech(text)


def _check_higgs_tts3_options(
    *,
    speaker_artifact_id: str,
    speaker_transcript_text: str | None,
    preset_speaker: str | None,
    text_format: SynthesisTextFormat,
) -> None:
    if not speaker_artifact_id:
        raise ValidationError(
            "dictator.grpc.voice.speaker_artifact_required",
            "speaker_artifact_id is required for higgs_tts3 synthesis",
        )
    check_higgs_tts3_transcript(speaker_transcript_text)
    if preset_speaker:
        raise ValidationError(
            "dictator.synthesis.higgs_tts3.speaker_unsupported",
            "higgs_tts3 uses the voice of speaker_artifact_id and does not accept preset_speaker",
        )
    if text_format == SynthesisTextFormat.SSML:
        raise _higgs_tts3_ssml_error()


def _higgs_tts3_ssml_error() -> ValidationError:
    return ValidationError("dictator.synthesis.higgs_tts3.ssml_unsupported", "higgs_tts3 does not accept SSML")


def _require_speech(text: str) -> None:
    if not has_speech(text):
        raise ValidationError("dictator.grpc.voice.missing_text", "the text contains no letters or digits")


def prepare_synthesis_request(
    artifact_store: LocalArtifactStore,
    *,
    speaker_artifact_id: str,
    text: str,
    text_artifact_id: str,
    language_code: str,
    max_duration_seconds: float,
    include_timeline: bool,
    engine: SynthesisEngine,
    speaker_transcript_text: str | None,
    preset_speaker: str | None = None,
    audio_format: SynthesisAudioFormat | None = None,
    text_format: SynthesisTextFormat = SynthesisTextFormat.AUTO,
) -> PreparedSynthesisRequest:
    if not math.isfinite(max_duration_seconds) or max_duration_seconds < 0:
        raise ValidationError(
            "dictator.synthesis.duration_invalid",
            "max_duration_seconds must be zero or a positive number",
        )
    if text_format == SynthesisTextFormat.HIGGS_CONTROL_TOKENS and engine != SynthesisEngine.HIGGS_TTS3:
        raise ValidationError(
            "dictator.synthesis.higgs_tts3.control_format_unsupported",
            "Higgs control tokens require the higgs_tts3 engine",
        )
    speaker = None
    if engine == SynthesisEngine.HIGGS_TTS3:
        language_code = resolve_higgs_tts3_language(language_code)
        _check_higgs_tts3_options(
            speaker_artifact_id=speaker_artifact_id,
            speaker_transcript_text=speaker_transcript_text,
            preset_speaker=preset_speaker,
            text_format=text_format,
        )
        speaker = artifact_store.get_artifact(speaker_artifact_id)
    if engine == SynthesisEngine.POCKET_TTS:
        language_code = _resolve_pocket_tts_language(
            language_code=language_code,
            speaker_artifact_id=speaker_artifact_id,
            speaker_transcript_text=speaker_transcript_text,
            preset_speaker=preset_speaker,
            text_format=text_format,
        )
        preset_speaker = NARRATOR
    resolved_text = text
    if text_artifact_id:
        resolved_text = artifact_store.read_text(text_artifact_id)
    if not resolved_text.strip():
        raise ValidationError(
            "dictator.grpc.voice.missing_text",
            "text or text_artifact_id is required",
        )
    if engine == SynthesisEngine.HIGGS_TTS3:
        check_higgs_tts3_text(resolved_text, text_format, language_code)
    else:
        reject_control_tokens("text", resolved_text)
    if engine == SynthesisEngine.POCKET_TTS:
        if looks_like_ssml(resolved_text):
            raise _pocket_tts_ssml_error()
        _require_speech(resolved_text)
    return PreparedSynthesisRequest(
        speaker_record=speaker,
        synthesis_request=SynthesisRequest(
            engine=engine,
            speaker_wav=speaker.path if speaker is not None else None,
            text=resolved_text,
            language_code=language_code or "ru",
            cap_seconds=max_duration_seconds or None,
            speaker_artifact_id=speaker_artifact_id or None,
            speaker_transcript_text=speaker_transcript_text,
            preset_speaker=preset_speaker,
            audio_format=audio_format,
            text_format=text_format,
        ),
        include_timeline=include_timeline,
        audio_format=audio_format
        or (SILERO_RU_SYNTHESIS_AUDIO_FORMAT if engine == SynthesisEngine.SILERO_RU else DEFAULT_SYNTHESIS_AUDIO_FORMAT),
    )


def execute_synthesis_request(
    *,
    artifact_store: LocalArtifactStore,
    execution_runtime,
    prepared: PreparedSynthesisRequest,
    progress_callback=None,
    should_stop: StopCheck = never_stop,
) -> SynthesisExecutionOutcome:
    from dictator.audio.ffmpeg_ops import concat_normalise
    from dictator.synthesis.service import cleanup_synthesis_result

    synthesis_service = execution_runtime.get_synthesis_service()
    result = None
    try:
        result = synthesis_service.synthesise_text(
            prepared.synthesis_request,
            progress_callback=progress_callback,
            should_stop=should_stop,
        )
        if hasattr(execution_runtime, "mark_synthesis_ready"):
            execution_runtime.mark_synthesis_ready()

        voice_label = (
            Path(prepared.speaker_record.filename).stem
            if prepared.speaker_record is not None
            else (prepared.synthesis_request.preset_speaker or prepared.synthesis_request.engine.value)
        )
        audio_reservation = artifact_store.reserve_artifact(
            f"{voice_label}_synth.wav",
            media_type="audio/wav",
            fallback_suffix=".wav",
        )
        try:
            concat_normalise(
                result.wav_paths,
                audio_reservation.path,
                prepared.synthesis_request.cap_seconds,
                target_sample_rate=prepared.audio_format.sample_rate_hz,
                # Higgs TTS 3 and Pocket TTS speak with an even volume. Leveling makes their speech swell, fade, and sound grainy.
                level_volume=prepared.synthesis_request.engine == SynthesisEngine.SILERO_RU,
            )
            if should_stop():
                raise CanceledError("dictator.synthesis.canceled", "speech synthesis was canceled")
            audio_duration_seconds = result.segments[-1].end_seconds if result.segments else 0.0
            audio_record = artifact_store.finalize_artifact(
                audio_reservation,
                audio_metadata=ArtifactAudioMetadata(
                    container=prepared.audio_format.container,
                    codec=prepared.audio_format.codec,
                    sample_rate_hz=prepared.audio_format.sample_rate_hz,
                    channel_count=prepared.audio_format.channel_count,
                    bit_depth=prepared.audio_format.bit_depth,
                    duration_seconds=audio_duration_seconds,
                ),
            )
        except Exception:
            artifact_store.discard_reservation(audio_reservation)
            raise

        timeline_segments = tuple(segment.to_timeline_dict() for segment in result.segments)
        timeline_artifact_id: str | None = None
        if prepared.include_timeline:
            voice_entry = {
                "id": prepared.synthesis_request.speaker_artifact_id or voice_label,
                "label": voice_label,
                "engine": prepared.synthesis_request.engine.value,
            }
            if prepared.speaker_record is not None:
                voice_entry["file"] = str(prepared.speaker_record.path)
            if prepared.synthesis_request.preset_speaker:
                voice_entry["speaker"] = prepared.synthesis_request.preset_speaker
            timeline_payload = {
                "textSegments": list(timeline_segments),
                "imageCues": [],
                "voices": [voice_entry],
            }
            try:
                timeline_record = artifact_store.write_artifact(
                    [json.dumps(timeline_payload, ensure_ascii=False, indent=2).encode("utf-8")],
                    filename=f"{Path(audio_record.filename).stem}.timeline.json",
                    media_type="application/json",
                    fallback_suffix=".json",
                )
            except Exception:
                artifact_store.delete_artifact(audio_record.artifact_id)
                raise
            timeline_artifact_id = timeline_record.artifact_id
        return SynthesisExecutionOutcome(
            audio_record=audio_record,
            audio_duration_seconds=audio_duration_seconds,
            audio_format=prepared.audio_format,
            chunk_count=len(result.wav_paths),
            timeline_artifact_id=timeline_artifact_id,
            timeline_segments=timeline_segments,
        )
    finally:
        if result is not None:
            cleanup_synthesis_result(result)
