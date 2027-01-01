"""Small HTTP bridge for a browser-based Dictator voice cloning demo."""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Callable
from urllib.parse import parse_qs, urlsplit

import grpc

from dictator.audio.ffmpeg_ops import audio_to_wav
from dictator.client.voice import SynthesisClient
from dictator.speech.v1 import artifacts_pb2, artifacts_pb2_grpc, voice_pb2
from dictator.synthesis.higgs.controls import controlled_chunks

INDEX_HTML_PATH = Path(__file__).with_name("index.html")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
UPLOAD_CHUNK_BYTES = 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
DEFAULT_LANGUAGE_CODE = "en"
DEFAULT_OUTPUT_FILENAME = "reading-in-your-voice.wav"
DICTATOR_URL_ENV = "VOICE_CLONE_DICTATOR_URL"
DICTATOR_AUTH_TOKEN_ENV = "DICTATOR_GRPC_AUTH_TOKEN"

VOICE_SAMPLE_TEXT = (
    "At the edge of the forest stood a little house with a blue door. "
    "Every evening, an old woman left a bowl of milk on the step. "
    "One night, someone knocked. “Who’s there?” she asked. "
    "A tiny voice answered, “It’s me! I’ve come to return your bowl.”"
)

GENESIS_EXCERPT = """Genesis 1:1-10, King James Version.
In the beginning God created the heaven and the earth.
And the earth was without form, and void; and darkness was upon the face of the deep.
And the Spirit of God moved upon the face of the waters.
And God said, Let there be light: and there was light.
And God saw the light, that it was good: and God divided the light from the darkness.
And God called the light Day, and the darkness he called Night. And the evening and the morning were the first day.
And God said, Let there be a firmament in the midst of the waters, and let it divide the waters from the waters.
And God made the firmament, and divided the waters which were under the firmament from the waters which were above the firmament: and it was so.
And God called the firmament Heaven. And the evening and the morning were the second day.
And God said, Let the waters under the heaven be gathered together unto one place, and let the dry land appear: and it was so.
And God called the dry land Earth; and the gathering together of the waters called he Seas: and God saw that it was good.
"""

ALICE_EXCERPT = """Alice's Adventures in Wonderland, Chapter I.
Alice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do.
Once or twice she had peeped into the book her sister was reading, but it had no pictures or conversations in it.
"And what is the use of a book," thought Alice, "without pictures or conversations?"
So she was considering in her own mind, as well as she could, whether the pleasure of making a daisy-chain would be worth the trouble of getting up and picking the daisies."""

WOODS_EXCERPT = """Stopping by Woods on a Snowy Evening, by Robert Frost.
Whose woods these are I think I know.
His house is in the village though;
He will not see me stopping here
To watch his woods fill up with snow.

My little horse must think it queer
To stop without a farmhouse near
Between the woods and frozen lake
The darkest evening of the year.

He gives his harness bells a shake
To ask if there is some mistake.
The only other sound's the sweep
Of easy wind and downy flake.

The woods are lovely, dark and deep,
But I have promises to keep,
And miles to go before I sleep,
And miles to go before I sleep."""


class ExampleRequestError(ValueError):
    """Raised when the example request cannot be fulfilled."""


@dataclass(frozen=True)
class VoiceCloneResult:
    filename: str
    media_type: str
    content: bytes


@dataclass(frozen=True)
class VoiceCloneJob:
    job_id: str
    state: str
    error_code: str = ""
    error_message: str = ""
    estimated_total_chunks: int = 0
    completed_chunks: int = 0
    audio_artifact_id: str = ""

    def progress_percent(self) -> float:
        if self.state == "SYNTHESIS_JOB_STATE_SUCCEEDED":
            return 1.0
        if self.state == "SYNTHESIS_JOB_STATE_QUEUED":
            return 0.0
        total_chunks = max(self.estimated_total_chunks, 0)
        if self.state != "SYNTHESIS_JOB_STATE_RUNNING":
            return 0.0
        if total_chunks <= 0:
            return 0.1
        completed_chunks = max(0, min(self.completed_chunks, total_chunks))
        if completed_chunks >= total_chunks:
            return 0.9
        estimated_progress = 0.1 + (((completed_chunks + 0.5) / total_chunks) * 0.75)
        return min(0.85, max(0.1, estimated_progress))

    def to_json_dict(self) -> dict[str, object]:
        return {
            "jobId": self.job_id,
            "state": self.state,
            "errorCode": self.error_code,
            "errorMessage": self.error_message,
            "estimatedTotalChunks": self.estimated_total_chunks,
            "completedChunks": self.completed_chunks,
            "progressPercent": self.progress_percent(),
            "audioReady": bool(self.audio_artifact_id),
        }


@dataclass(frozen=True)
class RenderPreset:
    preset_id: str
    label: str
    filename: str
    text: str


@dataclass(frozen=True)
class ReadingTarget:
    text: str
    text_format: int


DEFAULT_DELIVERY = "natural"
DELIVERY_CONTROLS = {
    "warm": "<|emotion:affection|>",
    "wonder": "<|emotion:awe|>",
    "whisper": "<|style:whispering|>",
    "slow": "<|prosody:speed_slow|>",
}


def reading_target(preset: RenderPreset, delivery: str) -> ReadingTarget:
    """Apply a named delivery to the English passage. The reference always stays plain."""
    if delivery == DEFAULT_DELIVERY:
        return ReadingTarget(preset.text, voice_pb2.SYNTHESIS_TEXT_FORMAT_PLAIN_TEXT)
    prefix = DELIVERY_CONTROLS.get(delivery)
    if prefix is None:
        raise ExampleRequestError("Unknown reading style.")
    lines = controlled_chunks(DEFAULT_LANGUAGE_CODE, preset.text)
    return ReadingTarget(
        "\n".join(prefix + line.text for line in lines),
        voice_pb2.SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS,
    )


DEFAULT_RENDER_PRESET_ID = "genesis"
RENDER_PRESETS = {
    "genesis": RenderPreset(
        preset_id="genesis",
        label="Genesis",
        filename="genesis-in-your-voice.wav",
        text=GENESIS_EXCERPT,
    ),
    "alice": RenderPreset(
        preset_id="alice",
        label="Alice in Wonderland",
        filename="alice-in-your-voice.wav",
        text=ALICE_EXCERPT,
    ),
    "woods": RenderPreset(
        preset_id="woods",
        label="Dark Woods",
        filename="dark-woods-in-your-voice.wav",
        text=WOODS_EXCERPT,
    ),
}

def load_index_html() -> str:
    return INDEX_HTML_PATH.read_text(encoding="utf-8")


def parse_grpc_target(raw_target: str) -> str:
    target = (raw_target or "").strip()
    if not target:
        raise ExampleRequestError("Dictator URL is required.")
    if "://" in target or any(character in target for character in "/?#"):
        raise ExampleRequestError("Dictator URL must be host:port only.")
    host, separator, port = target.rpartition(":")
    if not separator or not host or not port.isdigit():
        raise ExampleRequestError("Dictator URL must be host:port only.")
    return target


def resolve_bridge_target(configured_target: str | None) -> str:
    target = (configured_target or "").strip()
    if target:
        return target
    raise ExampleRequestError("Dictator bridge target is not configured.")


def resolve_bridge_auth_token(configured_token: str | None) -> str:
    token = (configured_token or "").strip()
    if token:
        return token
    raise ExampleRequestError("Dictator bridge auth token is not configured.")


def resolve_render_preset(raw_preset_id: str | None) -> RenderPreset:
    preset_id = (raw_preset_id or DEFAULT_RENDER_PRESET_ID).strip() or DEFAULT_RENDER_PRESET_ID
    preset = RENDER_PRESETS.get(preset_id)
    if preset is None:
        raise ExampleRequestError(f"Unknown reading selection: {preset_id}")
    return preset


def build_auth_metadata(auth_token: str) -> list[tuple[str, str]]:
    token = (auth_token or "").strip()
    if not token:
        raise ExampleRequestError("Auth token is required.")
    return [("authorization", f"Bearer {token}")]


def create_channel(target: str) -> grpc.Channel:
    return grpc.insecure_channel(target)


def iter_upload_chunks(filename: str, media_type: str, payload: bytes):
    yield artifacts_pb2.UploadArtifactChunk(
        metadata=artifacts_pb2.UploadArtifactMetadata(
            filename=filename,
            media_type=media_type,
        )
    )
    for start in range(0, len(payload), UPLOAD_CHUNK_BYTES):
        yield artifacts_pb2.UploadArtifactChunk(content=payload[start : start + UPLOAD_CHUNK_BYTES])


def upload_artifact(
    stub: artifacts_pb2_grpc.ArtifactServiceStub,
    *,
    filename: str,
    media_type: str,
    payload: bytes,
    metadata: list[tuple[str, str]],
) -> str:
    response = stub.UploadArtifact(iter_upload_chunks(filename, media_type, payload), metadata=metadata)
    return response.artifact.artifact_id


def download_artifact(
    stub: artifacts_pb2_grpc.ArtifactServiceStub,
    *,
    artifact_id: str,
    metadata: list[tuple[str, str]],
) -> VoiceCloneResult:
    chunks = stub.DownloadArtifact(
        artifacts_pb2.DownloadArtifactRequest(
            artifact_id=artifact_id,
            chunk_size=DOWNLOAD_CHUNK_BYTES,
        ),
        metadata=metadata,
    )
    filename = DEFAULT_OUTPUT_FILENAME
    media_type = "application/octet-stream"
    content = bytearray()
    for chunk in chunks:
        if chunk.artifact.filename:
            filename = chunk.artifact.filename
        if chunk.artifact.media_type:
            media_type = chunk.artifact.media_type
        if chunk.content:
            content.extend(chunk.content)
    return VoiceCloneResult(filename=filename, media_type=media_type, content=bytes(content))


def synthesize_selected_reading(
    *,
    dictator_url: str,
    auth_token: str,
    audio_payload: bytes,
    audio_filename: str,
    audio_media_type: str,
    render_preset_id: str = DEFAULT_RENDER_PRESET_ID,
    delivery: str = DEFAULT_DELIVERY,
    language_code: str = DEFAULT_LANGUAGE_CODE,
    channel_factory: Callable[[str], grpc.Channel] = create_channel,
) -> VoiceCloneResult:
    if not audio_payload:
        raise ExampleRequestError("A recorded voice sample is required.")
    render_preset = resolve_render_preset(render_preset_id)
    reading = reading_target(render_preset, delivery)
    target = parse_grpc_target(dictator_url)
    metadata = build_auth_metadata(auth_token)
    speaker_payload, speaker_filename, speaker_media_type = normalise_recorded_audio(
        audio_payload,
        audio_filename,
        audio_media_type,
    )
    channel = channel_factory(target)
    try:
        artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(channel)
        synthesis_client = SynthesisClient(channel, metadata=metadata)
        source_artifact_id = upload_artifact(
            artifact_stub,
            filename=speaker_filename,
            media_type=speaker_media_type,
            payload=speaker_payload,
            metadata=metadata,
        )
        synthesis_request_kwargs = {
            "speaker_artifact_id": source_artifact_id,
            "text": reading.text,
            "text_format": reading.text_format,
            "language_code": language_code,
            "synthesis_engine": voice_pb2.SYNTHESIS_ENGINE_HIGGS_TTS3,
            "speaker_transcript_text": VOICE_SAMPLE_TEXT,
        }
        synthesis_result = synthesis_client.synthesize(**synthesis_request_kwargs)
        result = download_artifact(
            artifact_stub,
            artifact_id=synthesis_result.audio_artifact_id,
            metadata=metadata,
        )
        return VoiceCloneResult(
            filename=render_preset.filename,
            media_type=result.media_type,
            content=result.content,
        )
    finally:
        channel.close()


def submit_selected_reading_job(
    *,
    dictator_url: str,
    auth_token: str,
    audio_payload: bytes,
    audio_filename: str,
    audio_media_type: str,
    render_preset_id: str = DEFAULT_RENDER_PRESET_ID,
    delivery: str = DEFAULT_DELIVERY,
    language_code: str = DEFAULT_LANGUAGE_CODE,
    channel_factory: Callable[[str], grpc.Channel] = create_channel,
) -> VoiceCloneJob:
    if not audio_payload:
        raise ExampleRequestError("A recorded voice sample is required.")
    render_preset = resolve_render_preset(render_preset_id)
    reading = reading_target(render_preset, delivery)
    target = parse_grpc_target(dictator_url)
    metadata = build_auth_metadata(auth_token)
    speaker_payload, speaker_filename, speaker_media_type = normalise_recorded_audio(
        audio_payload,
        audio_filename,
        audio_media_type,
    )
    channel = channel_factory(target)
    try:
        artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(channel)
        synthesis_client = SynthesisClient(channel, metadata=metadata)
        source_artifact_id = upload_artifact(
            artifact_stub,
            filename=speaker_filename,
            media_type=speaker_media_type,
            payload=speaker_payload,
            metadata=metadata,
        )
        submitted = synthesis_client.submit_synthesize_job(
            speaker_artifact_id=source_artifact_id,
            text=reading.text,
            text_format=reading.text_format,
            language_code=language_code,
            synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_HIGGS_TTS3,
            speaker_transcript_text=VOICE_SAMPLE_TEXT,
        )
        return VoiceCloneJob(
            job_id=submitted.job_id,
            state=submitted.state,
            estimated_total_chunks=submitted.estimated_total_chunks,
            completed_chunks=submitted.completed_chunks,
        )
    finally:
        channel.close()


def get_selected_reading_job(
    *,
    dictator_url: str,
    auth_token: str,
    job_id: str,
    channel_factory: Callable[[str], grpc.Channel] = create_channel,
) -> VoiceCloneJob:
    target = parse_grpc_target(dictator_url)
    metadata = build_auth_metadata(auth_token)
    channel = channel_factory(target)
    try:
        synthesis_client = SynthesisClient(channel, metadata=metadata)
        job = synthesis_client.get_synthesis_job(job_id)
        return VoiceCloneJob(
            job_id=job.job_id,
            state=job.state,
            error_code=job.error_code,
            error_message=job.error_message,
            estimated_total_chunks=job.estimated_total_chunks,
            completed_chunks=job.completed_chunks,
            audio_artifact_id=job.result.audio_artifact_id if job.result is not None else "",
        )
    finally:
        channel.close()


def download_selected_reading_job_audio(
    *,
    dictator_url: str,
    auth_token: str,
    job_id: str,
    render_preset_id: str = DEFAULT_RENDER_PRESET_ID,
    channel_factory: Callable[[str], grpc.Channel] = create_channel,
) -> VoiceCloneResult:
    render_preset = resolve_render_preset(render_preset_id)
    target = parse_grpc_target(dictator_url)
    metadata = build_auth_metadata(auth_token)
    channel = channel_factory(target)
    try:
        artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(channel)
        synthesis_client = SynthesisClient(channel, metadata=metadata)
        job = synthesis_client.get_synthesis_job(job_id)
        if job.state == "SYNTHESIS_JOB_STATE_FAILED":
            detail = job.error_message or job.error_code or "voice generation failed"
            raise ExampleRequestError(detail)
        if job.result is None or not job.result.audio_artifact_id:
            raise ExampleRequestError("Voice generation is not ready yet.")
        result = download_artifact(
            artifact_stub,
            artifact_id=job.result.audio_artifact_id,
            metadata=metadata,
        )
        return VoiceCloneResult(
            filename=render_preset.filename,
            media_type=result.media_type,
            content=result.content,
        )
    finally:
        channel.close()


def decode_request_payload(raw_body: bytes) -> dict[str, str]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExampleRequestError("Request body must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ExampleRequestError("Request body must be a JSON object.")
    return payload


def decode_audio_base64(value: str) -> bytes:
    encoded = (value or "").strip()
    if not encoded:
        raise ExampleRequestError("Recorded audio is required.")
    prefix, separator, suffix = encoded.partition(",")
    candidate = suffix if separator and prefix.startswith("data:") else encoded
    try:
        return base64.b64decode(candidate, validate=True)
    except ValueError as exc:
        raise ExampleRequestError("Recorded audio must be base64 encoded.") from exc


def normalise_recorded_audio(
    audio_payload: bytes,
    audio_filename: str,
    audio_media_type: str,
    *,
    max_duration_seconds: float | None = None,
) -> tuple[bytes, str, str]:
    if not audio_payload:
        raise ExampleRequestError("A recorded voice sample is required.")

    source_name = Path((audio_filename or "").strip() or "voice-sample.webm").name or "voice-sample.webm"
    source_stem = Path(source_name).stem or "voice-sample"
    with tempfile.TemporaryDirectory(prefix="voice_clone_demo_") as tmpdir:
        source_path = Path(tmpdir) / source_name
        output_filename = f"{source_stem}.wav"
        if output_filename == source_name:
            output_filename = f"{source_stem}-normalised.wav"
        output_path = Path(tmpdir) / output_filename
        source_path.write_bytes(audio_payload)
        try:
            audio_to_wav(source_path, output_path, max_duration_seconds=max_duration_seconds)
        except Exception as exc:  # pragma: no cover - integration safety
            raise ExampleRequestError(
                f"Recorded audio could not be converted to WAV from {audio_media_type or 'the provided media type'}."
            ) from exc
        return output_path.read_bytes(), output_path.name, "audio/wav"


def choose_download_filename(filename: str) -> str:
    cleaned = Path((filename or "").strip() or DEFAULT_OUTPUT_FILENAME).name
    return cleaned or DEFAULT_OUTPUT_FILENAME


def build_handler(
    *,
    index_html: str | None = None,
    synthesizer: Callable[..., VoiceCloneResult] = synthesize_selected_reading,
    job_submitter: Callable[..., VoiceCloneJob] = submit_selected_reading_job,
    job_getter: Callable[..., VoiceCloneJob] = get_selected_reading_job,
    job_audio_downloader: Callable[..., VoiceCloneResult] = download_selected_reading_job_audio,
    default_dictator_url: str | None = None,
    default_auth_token: str | None = None,
):
    html = index_html if index_html is not None else load_index_html()
    configured_default_dictator_url = (
        default_dictator_url if default_dictator_url is not None else os.getenv(DICTATOR_URL_ENV, "")
    ).strip() or None
    configured_auth_token = (
        default_auth_token if default_auth_token is not None else os.getenv(DICTATOR_AUTH_TOKEN_ENV, "")
    ).strip() or None

    class VoiceCloneDemoHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: HTTPStatus, payload: dict[str, object]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: HTTPStatus, *, body: bytes, media_type: str, filename: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Disposition", f'attachment; filename="{choose_download_filename(filename)}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed_path = urlsplit(self.path)
            if parsed_path.path == "/":
                body = html.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            job_match = re.fullmatch(r"/api/clone-jobs/([0-9a-fA-F]+)", parsed_path.path)
            if job_match is not None:
                try:
                    dictator_url = resolve_bridge_target(configured_default_dictator_url)
                    auth_token = resolve_bridge_auth_token(configured_auth_token)
                    job = job_getter(
                        dictator_url=dictator_url,
                        auth_token=auth_token,
                        job_id=job_match.group(1),
                    )
                except ExampleRequestError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                except grpc.RpcError as exc:
                    self._send_json(
                        HTTPStatus.BAD_GATEWAY,
                        {"error": f"Dictator request failed with {exc.code().name}: {exc.details()}"},
                    )
                    return
                self._send_json(HTTPStatus.OK, job.to_json_dict())
                return

            audio_match = re.fullmatch(r"/api/clone-jobs/([0-9a-fA-F]+)/audio", parsed_path.path)
            if audio_match is not None:
                query = parse_qs(parsed_path.query, keep_blank_values=False)
                try:
                    dictator_url = resolve_bridge_target(configured_default_dictator_url)
                    auth_token = resolve_bridge_auth_token(configured_auth_token)
                    result = job_audio_downloader(
                        dictator_url=dictator_url,
                        auth_token=auth_token,
                        job_id=audio_match.group(1),
                        render_preset_id=query.get("renderPreset", [DEFAULT_RENDER_PRESET_ID])[0],
                    )
                except ExampleRequestError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                    return
                except grpc.RpcError as exc:
                    self._send_json(
                        HTTPStatus.BAD_GATEWAY,
                        {"error": f"Dictator request failed with {exc.code().name}: {exc.details()}"},
                    )
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    body=result.content,
                    media_type=result.media_type,
                    filename=result.filename,
                )
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in {"/api/clone", "/api/clone-jobs"}:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Use application/json."})
                return
            content_length = int(self.headers.get("Content-Length", "0") or "0")
            request_payload = self.rfile.read(content_length)
            try:
                payload = decode_request_payload(request_payload)
                dictator_url = resolve_bridge_target(configured_default_dictator_url)
                auth_token = resolve_bridge_auth_token(configured_auth_token)
                request_kwargs = {
                    "dictator_url": dictator_url,
                    "auth_token": auth_token,
                    "audio_payload": decode_audio_base64(str(payload.get("audioBase64", ""))),
                    "audio_filename": str(payload.get("audioFilename", "voice-sample.webm")),
                    "audio_media_type": str(payload.get("audioMediaType", "audio/webm")),
                    "render_preset_id": str(payload.get("renderPreset", DEFAULT_RENDER_PRESET_ID)),
                    "delivery": str(payload.get("delivery", DEFAULT_DELIVERY)),
                    "language_code": str(payload.get("languageCode", DEFAULT_LANGUAGE_CODE))
                    or DEFAULT_LANGUAGE_CODE,
                }
                if self.path == "/api/clone":
                    result = synthesizer(**request_kwargs)
                else:
                    job = job_submitter(**request_kwargs)
            except ExampleRequestError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            except grpc.RpcError as exc:
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {
                        "error": f"Dictator request failed with {exc.code().name}: {exc.details()}",
                    },
                )
                return
            if self.path == "/api/clone":
                self._send_bytes(
                    HTTPStatus.OK,
                    body=result.content,
                    media_type=result.media_type,
                    filename=result.filename,
                )
                return
            self._send_json(HTTPStatus.ACCEPTED, job.to_json_dict())

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

    return VoiceCloneDemoHandler


def serve(*, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    server = ThreadingHTTPServer((host, port), build_handler())
    print(f"Voice clone demo listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    serve(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
