# Dictator Client Integration Guide

This document describes the current client-facing contract for Dictator's gRPC API, the expected integration path, and the recommended usage patterns.

## Scope

The Python helper surface currently exported from `dictator.client` is:

- `DictationClient`
- `DiarizationClient`
- `SubtitleClient`
- `AlignmentClient`
- `SynthesisClient`
- `ReferenceSampleClient`
- `RemoteJobFailedError`

Result and job dataclasses are also exported for those clients.

The [Speech v1 schemas](../proto/dictator/speech/v1) define the wire contract.
Dictator ships the generated Python bindings. Other clients can generate bindings
from the same schema revision. Dictator has retired [Go SDK publication](go-sdk-publication.md).

The maintained Python clients are the intended ergonomic layer for Python integrations because they handle:

- artifact upload-first request shaping
- async submit/get/wait polling
- stable error surfacing
- compatibility fallback where that is part of the client contract

For non-Python integrations, generated stubs are the right baseline. Recreate the same thin wrapper pattern in that language rather than embedding job polling and upload orchestration ad hoc throughout application code.

## Service configuration and auth

For service startup, `config.yml` is the source of truth.

- `serve.py` reads only `--config`
- environment variables are used only to resolve `${...}` placeholders inside the config file
- the checked-in `config.yml` enumerates the supported service settings

Clients authenticate with gRPC metadata:

```python
metadata = (("x-dictator-token", token),)
```

Typical channel setup:

```python
import grpc

from dictator.client import DictationClient

channel = grpc.insecure_channel("127.0.0.1:50051")
client = DictationClient(channel, metadata=(("x-dictator-token", token),))
```

For direct artifact upload/download or unsupported custom flows, use the generated stubs alongside the maintained clients.

## Transport model

Dictator is artifact-first.

The intended integration path is:

1. upload input audio as an artifact
2. call a unary business RPC that references the uploaded artifact id
3. receive structured output and any derived artifact ids
4. download derived artifacts only when needed

The convenience clients perform the upload step automatically.

Uploaded audio artifacts must be complete, finalized, decodable media files. Dictator does not accept streaming fragments or partially finalized container data. Browser clients using `MediaRecorder` must wait for recording shutdown and final `dataavailable` delivery before uploading; for WebM/Matroska, uploading only an EBML initialization/header fragment is outside the contract and will fail during decode.

## Universal async job contract

All slow endpoints that support jobs follow the same shape:

- `submit_*_job(...)`
- `get_*_job(job_id)`
- `wait_for_*_job(job_id, timeout_seconds=..., poll_interval_seconds=...)`

Submit methods return a `*Job` object with:

- `job_id`
- `state`
- `source_artifact_id`

Poll methods return the same plus:

- `error_code`
- `error_message`
- `created_at_unix_seconds`
- `started_at_unix_seconds`
- `finished_at_unix_seconds`
- `result` on success

The shared polling helper treats any state ending in:

- `_SUCCEEDED` as terminal success
- `_FAILED` as terminal failure

`wait_for_*_job(...)` behavior:

- returns the terminal job on success
- raises `RemoteJobFailedError` on remote job failure
- raises `TimeoutError` if the deadline is exceeded
- accepts `timeout_seconds=None` for no deadline

## Blocking convenience methods

Each client also exposes blocking convenience methods that hide explicit job polling.

These methods:

- upload the audio artifact
- submit the async job
- wait for completion
- return the final result object

This is the default integration path for most callers.

### Compatibility fallback

The following convenience methods first try the async contract and fall back to the synchronous RPC when the server returns `UNIMPLEMENTED` or `"... job manager is not configured"`:

- `DictationClient.dictate_file(...)`
- `DictationClient.dictate_bytes(...)`
- `SubtitleClient.render_file(...)`
- `SubtitleClient.render_bytes(...)`
- `AlignmentClient.align_file(...)`
- `AlignmentClient.align_bytes(...)`

This fallback exists for compatibility with older or partially configured servers. New integrations should treat the async path as primary.

`SynthesisClient.synthesize(...)` and `ReferenceSampleClient.extract_file(...)` / `extract_bytes(...)` use the async job path directly and do not provide a sync fallback.

## Endpoint-specific contracts

### Dictation

Client:

- `DictationClient`

Blocking methods:

- `dictate_file(...)`
- `dictate_bytes(...)`

Async methods:

- `submit_dictate_file_job(...)`
- `submit_dictate_bytes_job(...)`
- `get_dictation_job(...)`
- `wait_for_dictation_job(...)`

Important arguments:

- `model_size`
- `language_code`
- `autodetect_language`
- `include_word_segments`

Rules:

- `language_code` and `autodetect_language=True` must not both be set
- if no `language_code` is given, set `autodetect_language=True`
- the referenced `audio_artifact_id` must point to a complete, finalized, decodable audio artifact, not an in-progress recording fragment

Result:

- `text`
- `language_code`
- `artifact_id`
- optional `words`

### Input Audio Measurements

Successful input operations expose `input_audio_usage` in their direct responses and durable job responses.
The supported operations are transcription, alignment, diarization, subtitles, and reference extraction.
Diarization uses only its asynchronous job API.
The maintained Python result types expose the same typed value.

`sample_count` is the exact count of decoded mono samples submitted for processing.
`sample_rate_hz` is the sample rate of those samples.
The exact duration in seconds is `sample_count / sample_rate_hz`.
The measurement describes one input, independent of repeated model passes.
Word timestamps, artifact metadata, selected clips, and output text do not supply this measurement.

Transcription measures the actual 16000 Hz array passed to Whisper.
Alignment measures the array loaded by WhisperX before alignment.
Diarization preserves the measurement from its transcription pass over the same input.
Subtitle transcription and forced alignment preserve their respective native measurements.
Language detection does not multiply the input duration.
Reference extraction records the full decoded input, independent of the selected reference clip.

The measurement remains available when callers omit optional word, subtitle, or speaker output.
Queued, running, canceled, and failed jobs without a completed result omit the measurement.
Absence does not mean zero usage or establish a charge policy.
Successful job records retain the quantities across a server restart.
Python clients reject successful responses with absent measurements or invalid quantities.

Each current input-job schema requires the `input_audio_usage` key.
Incomplete records contain JSON `null`. Successful records contain both exact integer fields.
The reader rejects missing keys, invalid integer quantities, and successful records with null usage.
It does not infer measurements for older records.
Operators must account for this storage contract before a separately authorized production activation.

### Queued Job Cancellation

The job manager removes the queued future under its lock, then invokes cancellation outside the lock.
This permits the future's completion callback to acquire the manager lock.
A successful queued cancellation releases one queue slot.
Repeated cancellation preserves the terminal state and cannot release another slot.

### Diarization

Client:

- `DiarizationClient`

Blocking methods:

- `diarize_file(...)`
- `diarize_bytes(...)`

Async methods:

- `submit_diarize_file_job(...)`
- `submit_diarize_bytes_job(...)`
- `get_diarization_job(...)`
- `wait_for_diarization_job(...)`

Important arguments:

- `include_words`
- `include_utterances`
- `include_speakers`
- `include_speaker_segments`
- `utterance_gap_seconds`
- `persist_json_artifact`

Rules:

- Use the job RPCs for all diarization work.
- Do not call `DiarizeAudio` for diarization work.
- `DiarizeAudio` returns `FAILED_PRECONDITION` and `dictator.grpc.diarization.job_required`.
- `diarize_file(...)` and `diarize_bytes(...)` use only the job RPCs.

Best practice:

- set `persist_json_artifact=True` if you need a durable diarization artifact id for later retrieval or cross-process handoff

Result:

- `text`
- `language_code`
- `source_artifact_id`
- `diarization`
- optional `diarization_artifact_id`

### Subtitles

Client:

- `SubtitleClient`

Blocking methods:

- `render_file(...)`
- `render_bytes(...)`

Async methods:

- `submit_render_file_job(...)`
- `submit_render_bytes_job(...)`
- `get_subtitle_job(...)`
- `wait_for_subtitle_job(...)`

Important arguments:

- `granularity`: `"words"` or `"sentences"`
- `group_size`
- `source_text`
- `source_text_file`
- `source_text_name`
- `include_srt_text`

Rules:

- `source_text` and `source_text_file` must not both be set
- when source text is provided, the result mode is `forced_alignment`
- otherwise the result mode is `transcription`

Result:

- `language_code`
- `mode`
- `granularity`
- `group_size`
- `source_artifact_id`
- `srt_artifact_id`
- `srt_text`
- `cues`

### Speech synthesis

Client:

- `SynthesisClient`

Blocking methods:

- `list_synthesis_voices(...)`
- `synthesize(...)`

Async methods:

- `submit_synthesize_job(...)`
- `get_synthesis_job(...)`
- `wait_for_synthesis_job(...)`

Important arguments:

- `speaker_artifact_id`
- `text`
- `text_artifact_id`
- `language_code`
- `max_duration_seconds`
- `include_timeline`
- `synthesis_engine`: optional; omitted means language-based defaulting
- `speaker_transcript_text`
- `preset_speaker`: optional preset voice for preset-speaker engines
- `audio_format`: optional requested output format
- `text_format` selects the target syntax. Use `SYNTHESIS_TEXT_FORMAT_SSML` for Silero Russian SSML and `SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS` for explicit Higgs delivery controls.

Rules:

- omitted `synthesis_engine` resolves to Higgs TTS 3 when reference-speaker fields are supplied; otherwise it resolves to Silero Russian TTS for `language_code=ru*` and Higgs TTS 3 for other languages
- Higgs TTS 3 voice cloning requires `speaker_artifact_id` and `speaker_transcript_text`. See [Higgs TTS 3](#higgs-tts-3).
- `synthesis_engine` value `1` is retired. The service rejects it with `INVALID_ARGUMENT`.
- Silero Russian TTS uses preset speakers returned by `list_synthesis_voices(...)`, defaults to `baya`, and currently accepts `aidar`, `baya`, `kseniya`, `eugene`, or `xenia`
- Silero Russian TTS accepts SSML text with `<speak>`, `<break>`, `<prosody>`, `<p>`, and `<s>`; SSML can be requested explicitly with `text_format=SYNTHESIS_TEXT_FORMAT_SSML`, and omitted text format auto-detects a `<speak>` root for Silero only
- The spoken text of one Silero SSML request can have a maximum of 600 characters. Longer plain text is divided automatically.
- Pocket TTS is used only when `synthesis_engine` is `SYNTHESIS_ENGINE_POCKET_TTS`. See [Pocket TTS](#pocket-tts).
- set exactly one of `text` or `text_artifact_id`
- after a client cancels, or the deadline of a direct request passes, synthesis stops before the next chunk. The service removes the incomplete output.
- omitted `audio_format` resolves to WAV / PCM signed 16-bit little-endian / 24000 Hz / mono / 16-bit
- Higgs TTS 3, Silero Russian TTS, and Pocket TTS accept a positive `audio_format.sample_rate_hz`; generated chunks are resampled to the requested output rate
- unsupported requested output formats fail validation instead of silently returning another format

Result:

- `audio_artifact_id`
- `audio_duration_seconds`
- `resolved_audio_format`
- `audio_artifact.audio_metadata` on the raw protobuf response includes the resolved container, codec, sample rate, channel count, bit depth, and duration
- optional `timeline_artifact_id`
- `chunk_count`

Minimal Python example:

```python
import grpc

from dictator.client import SynthesisClient
from dictator.speech.v1 import artifacts_pb2, artifacts_pb2_grpc


def iter_upload(filename: str, media_type: str, payload: bytes):
    yield artifacts_pb2.UploadArtifactChunk(
        metadata=artifacts_pb2.UploadArtifactMetadata(
            filename=filename,
            media_type=media_type,
        )
    )
    yield artifacts_pb2.UploadArtifactChunk(content=payload)


token = "your-token"
metadata = (("x-dictator-token", token),)

channel = grpc.insecure_channel("127.0.0.1:50051")
artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(channel)
upload = artifact_stub.UploadArtifact(
    iter_upload("speaker.wav", "audio/wav", open("speaker.wav", "rb").read()),
    metadata=metadata,
)

client = SynthesisClient(channel, metadata=metadata)
result = client.synthesize(
    speaker_artifact_id=upload.artifact.artifact_id,
    text="Hello from Dictator.",
    language_code="en",
    speaker_transcript_text="The transcript of the reference sample.",
)
print(result.audio_artifact_id)
```

Minimal Russian preset-speaker example:

```python
import grpc

from dictator.client import SynthesisClient
from dictator.speech.v1 import voice_pb2

channel = grpc.insecure_channel("127.0.0.1:50051")
client = SynthesisClient(channel, metadata=(("x-dictator-token", token),))
voices = client.list_synthesis_voices(
    language_code="ru",
    synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_SILERO_RU,
)
print([voice.voice_id for voice in voices])  # ["aidar", "baya", "kseniya", "eugene", "xenia"]
result = client.synthesize(
    text="Привет от Диктатора.",
    language_code="ru",
    preset_speaker="xenia",
)
print(result.audio_artifact_id)
print(result.resolved_audio_format.sample_rate_hz)  # 24000 by default
```

Minimal Russian SSML example:

```python
result = client.synthesize(
    text='<speak><prosody rate="slow">Стоит в поле теремок.</prosody><break time="500ms"/></speak>',
    language_code="ru",
    preset_speaker="xenia",
    text_format=voice_pb2.SYNTHESIS_TEXT_FORMAT_SSML,
)
print(result.audio_artifact_id)
```

#### Higgs TTS 3

Higgs TTS 3 speaks a text with the voice of a reference recording. Set `synthesis_engine` to `SYNTHESIS_ENGINE_HIGGS_TTS3`.

- `speaker_artifact_id` names the uploaded reference recording. `speaker_transcript_text` contains its exact words.
- The reference recording has a maximum duration of 30 seconds. Its transcript must contain only the words in this recording. Dictator adds 0.5 seconds of silence to the end of the recording, because Higgs can lose the first word of a chunk without it.
- `language_code` accepts the languages of the model card. An empty value means English.
- The target defaults to plain text. Only `SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS` enables [expressive controls](higgs-controls.md) in `text` or `text_artifact_id`. The transcript always requires plain text. Higgs rejects SSML and `preset_speaker`.
- The first request after a start of the model server takes 78 s to 95 s more. Use `submit_synthesize_job(...)` for these requests.

The service returns `INVALID_ARGUMENT` for a request that breaks these rules.
A missing or damaged model, or insufficient GPU memory, gives `FAILED_PRECONDITION`. Speech that is not complete after four attempts gives `INTERNAL`.
The `x-dictator-error-code` trailer contains the exact cause.

Use only voices with the recorded consent of the speaker. Read the [conditions of use](../dictator/synthesis/higgs/NOTICE.md).

For a controlled reading, use the same format on `synthesize` or `submit_synthesize_job`.
This example uses emotion, style, speed, pitch, expressiveness, a pause and a sound with its written cue.
Supply an authenticated `SynthesisClient`, the uploaded speaker artifact ID and the exact transcript.

```python
from dictator.speech.v1 import voice_pb2

job = client.submit_synthesize_job(
    synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_HIGGS_TTS3,
    speaker_artifact_id=speaker_artifact_id,
    speaker_transcript_text=transcript,
    language_code="en",
    text_format=voice_pb2.SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS,
    text=(
        "<|emotion:awe|><|style:whispering|>“A star!” "
        "<|prosody:speed_slow|><|prosody:pitch_low|><|prosody:expressive_high|>"
        "Watch the sky <|prosody:pause|> over the lake. "
        "<|sfx:laughter|>Haha, there it is!"
    ),
    include_timeline=True,
)
```

The timeline keeps `Haha, there it is!` and the original words of the other sentences.
The controls affect only the render. The [versioned fixtures](higgs-controls-v1.json) give
the expected text and the individual validation codes.

#### Pocket TTS

Pocket TTS has one female narrator in English, French, Spanish, and Russian.
It needs no reference sample and no external speech service.

- `synthesis_engine`: required. A request without an engine keeps the default selection, which is never Pocket TTS.
- `language_code`: required. The base language must be `en`, `fr`, `es`, or `ru`.
- `preset_speaker`: optional. The only value is `narrator`. Send it together with `synthesis_engine`. Without the engine, Silero rejects it.
- The service rejects SSML, `speaker_artifact_id`, and `speaker_transcript_text` with `INVALID_ARGUMENT`.
- Separate paragraphs with a blank line. A chunk never crosses a paragraph boundary.
- The service adds no pause between chunks. The timeline contains the original words.
- `max_duration_seconds` keeps complete chunks and omits the first chunk that does not fit.
- In Russian text, write numbers and Latin names in Russian words. The Russian model does not support digits or Latin letters. The service selects the stress of each word from a dictionary and the sentence. Acute accents and `ё` in the text replace that selection. In a compound, they replace it only for the part that contains them. The service does not change `е` to `ё`.

List the voices, then synthesize with each language:

```python
import grpc

from dictator.client import SynthesisClient
from dictator.speech.v1 import artifacts_pb2, artifacts_pb2_grpc, voice_pb2

metadata = (("x-dictator-token", token),)
channel = grpc.insecure_channel("127.0.0.1:50051")
client = SynthesisClient(channel, metadata=metadata)
artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(channel)
pocket_tts = voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS

for voice in client.list_synthesis_voices(synthesis_engine=pocket_tts):
    print(voice.language_code, voice.voice_id)  # "narrator" for en, fr, es, and ru

texts = {
    "en": "Good evening. The door is open.",
    "fr": "Bonsoir. La porte est ouverte.",
    "es": "Buenas noches. La puerta está abierta.",
    "ru": "Добрый вечер. Дверь открыта.",
}
for language, text in texts.items():
    result = client.synthesize(text=text, language_code=language, synthesis_engine=pocket_tts)
    chunks = artifact_stub.DownloadArtifact(
        artifacts_pb2.DownloadArtifactRequest(artifact_id=result.audio_artifact_id),
        metadata=metadata,
    )
    with open(f"{language}.wav", "wb") as audio:
        for chunk in chunks:
            audio.write(chunk.content)
```

Use a job for a long text:

```python
job = client.submit_synthesize_job(
    text=story,
    language_code="fr",
    synthesis_engine=pocket_tts,
    preset_speaker="narrator",
    include_timeline=True,
)
result = client.wait_for_synthesis_job(job.job_id).result
print(result.audio_duration_seconds, result.chunk_count, result.timeline_artifact_id)
```

### Alignment

Client:

- `AlignmentClient`

Blocking methods:

- `align_file(...)`
- `align_bytes(...)`

Async methods:

- `submit_align_file_job(...)`
- `submit_align_bytes_job(...)`
- `get_alignment_job(...)`
- `wait_for_alignment_job(...)`

Transcript inputs:

- `transcript_text`
- `transcript_file`
- `transcript_artifact_id`

Rule:

- exactly one transcript source must be set

Other important arguments:

- `language_code`
- `remove_punctuation`
- `include_srt_text`

Result:

- `language_code`
- `source_artifact_id`
- `srt_artifact_id`
- `srt_text`
- `words`

### Reference sample extraction

Client:

- `ReferenceSampleClient`

Blocking methods:

- `extract_file(...)`
- `extract_bytes(...)`

Async methods:

- `submit_extract_file_job(...)`
- `submit_extract_bytes_job(...)`
- `get_reference_sample_job(...)`
- `wait_for_reference_sample_job(...)`

Important arguments:

- `model_size`
- `language_code`
- `duration_seconds`
- `max_speech_rate`
- `min_centroid_hz`
- `max_centroid_hz`

Result:

- `sample_artifact_id`
- `trim_start_seconds`
- `trim_end_seconds`
- `window_start_seconds`
- `window_end_seconds`
- `dominant_speaker_word_count`

## Recommended integration path

Use the blocking convenience methods unless you have a concrete reason not to.

Good default pattern:

```python
import grpc

from dictator.client import AlignmentClient

channel = grpc.insecure_channel("127.0.0.1:50051")
client = AlignmentClient(channel, metadata=(("x-dictator-token", token),))
result = client.align_file(
    audio_path,
    transcript_file=transcript_path,
    language_code="en",
)
print(result.srt_artifact_id)
print(result.srt_text)
```

Use explicit jobs when:

- the caller owns its own polling loop
- the work is long-running and should survive process boundaries
- the caller wants to persist `job_id` and resume later
- the caller wants separate submit and observe phases

Explicit async pattern:

```python
job = client.submit_render_file_job(audio_path, autodetect_language=True)
job = client.wait_for_subtitle_job(job.job_id, timeout_seconds=900.0)
result = job.result
```

## Best practices

- Prefer convenience methods for normal request/response application code.
- Prefer explicit jobs for workflow engines, queue consumers, or external orchestrators.
- Persist `job_id` if completion may outlive the current process.
- Persist artifact ids when downstream steps need to fetch generated SRT, diarization JSON, or extracted samples later.
- Use `timeout_seconds=None` only when an external supervisor already owns cancellation.
- Keep `poll_interval_seconds` coarse enough to avoid unnecessary load; `1.0` second is the current default.
- Treat the sync fallback path as compatibility only. Do not depend on it for new deployments.
- When using subtitles with known source text, provide the source text so the service performs forced alignment instead of plain transcription.
- For alignment, validate transcript-source selection on the caller side as well: exactly one of inline text, transcript file, or transcript artifact id.

## gRPC-backed CLI wrappers

The following CLIs now use the client layer:

- `dictate.py`
- `subtitle.py`
- `align.py`

Their wait behavior is driven by `config.yml`:

- `execution.jobs.wait_timeout_seconds`
- `execution.jobs.poll_interval_seconds`

This keeps timeout and poll policy in service configuration rather than as per-invocation CLI flags.

## Current truth sources

If this document and the code diverge, trust the code and update this document immediately.

Primary truth sources:

- `dictator/client/*.py`
- [Speech v1 schema revision](../scripts/generate_grpc_stubs.py) and `dictator/speech/v1/*_pb2*.py`
- transport integration tests in `tests/integration/test_grpc_transport_integration.py`
- client tests in `tests/test_client_job_helpers.py` and `tests/test_client_alignment.py`
