import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

import grpc

from dictator.audio.usage import InputAudioUsage
from dictator.alignment.models import AlignTranscriptResult, AlignedWord
from dictator.alignment.srt import build_srt
from dictator.client import AlignmentClient, DiarizationClient, DictationClient, SubtitleClient, SynthesisClient
from dictator.diarization.models import (
    DiarizeAudioResult,
    DiarizedUtterance,
    DiarizedWord,
    SpeakerSummary,
    SpeakerSegment,
)
from dictator.runtime import InflightLimiter, MetricsRegistry
from dictator.runtime.jobs import (
    DiarizationJobManager,
    LocalDiarizationJobStore,
    LocalSynthesisJobStore,
    SynthesisJobManager,
)
from dictator.speech.v1 import (
    alignment_pb2,
    alignment_pb2_grpc,
    artifacts_pb2,
    artifacts_pb2_grpc,
    runtime_pb2,
    runtime_pb2_grpc,
    subtitle_pb2,
    subtitle_pb2_grpc,
    transcription_pb2,
    transcription_pb2_grpc,
    voice_pb2,
    voice_pb2_grpc,
)
from dictator.storage import LocalArtifactStore
from dictator.subtitles.service import SubtitleService
from dictator.synthesis.models import SynthesisEngine
from dictator.synthesis.pocket import LANGUAGES
from dictator.synthesis.service import SpeechSynthesisService
from dictator.transport.grpc.config import ServerConfig
from dictator.transport.grpc.server import build_server
from dictator.transport.grpc.services import ServiceContext
from dictator.transcription.models import TranscriptionResult, WordSegment
from pocket_tts_fakes import PASSAGES, FakePocketBackend, use_real_packages


class FakeTranscriptionService:
    def transcribe(
        self,
        audio,
        language=None,
        model_size="base",
        model=None,
        progress_cb=None,
    ):
        words = tuple(
            self.transcribe_word_segments(
                audio,
                language=language,
                model_size=model_size,
                model=model,
                progress_cb=progress_cb,
            )
        )
        return TranscriptionResult(
            language=language or "en",
            words=words,
            input_audio_usage=InputAudioUsage(16000, 16000),
        )

    def transcribe_word_segments(
        self,
        audio,
        language=None,
        model_size="base",
        model=None,
        progress_cb=None,
    ):
        if model_size == "sleep":
            time.sleep(0.05)
        if progress_cb is not None:
            progress_cb(1.0)
        return [
            WordSegment("hello", 0.0, 0.4),
            WordSegment("world", 0.4, 0.9),
        ]


class FakeAlignmentService:
    def align(self, request):
        words = (
            AlignedWord("hello", 0.0, 0.4),
            AlignedWord("world", 0.4, 0.9),
        )
        srt_text = build_srt(words)
        if request.output_srt_path is not None:
            request.output_srt_path.write_text(srt_text, encoding="utf-8")
        return AlignTranscriptResult(
            input_audio_usage=InputAudioUsage(16000, 16000),
            audio_path=request.audio_path,
            language=request.language or "en",
            words=words,
            srt_text=srt_text,
            output_srt_path=request.output_srt_path,
        )


class FakeDiarizationService:
    def diarize(self, request, model=None, diarization_pipeline=None):
        words = (
            DiarizedWord("hello", 0.0, 0.4, "S1"),
            DiarizedWord("again", 0.45, 0.8, "S1"),
            DiarizedWord("world", 1.2, 1.6, "S2"),
        )
        utterances = (
            DiarizedUtterance("S1", 0.0, 0.8, "hello again", words[:2]),
            DiarizedUtterance("S2", 1.2, 1.6, "world", words[2:]),
        )
        speaker_segments = (
            SpeakerSegment("S1", 0.0, 1.0, raw_label="speaker_a"),
            SpeakerSegment("S2", 1.0, 2.0, raw_label="speaker_b"),
        )
        speakers = (
            SpeakerSummary("S1", word_count=2, utterance_count=1, total_duration_seconds=1.0),
            SpeakerSummary("S2", word_count=1, utterance_count=1, total_duration_seconds=1.0),
        )
        return DiarizeAudioResult(
            input_audio_usage=InputAudioUsage(16000, 16000),
            language=request.language or "en",
            text="hello again world",
            words=words,
            utterances=utterances,
            speakers=speakers,
            speaker_segments=speaker_segments,
        )


class FakeRuntime:
    def __init__(self):
        self.transcription_service = FakeTranscriptionService()
        self.alignment_service = FakeAlignmentService()
        self.diarization_service = FakeDiarizationService()
        self.pocket = FakePocketBackend()
        self.synthesis_service = SpeechSynthesisService(backends={SynthesisEngine.POCKET_TTS: self.pocket})

    def get_transcription_service(self):
        return self.transcription_service

    def get_alignment_service(self):
        return self.alignment_service

    def get_diarization_service(self):
        return self.diarization_service

    def get_subtitle_service(self):
        return SubtitleService(
            transcription_service=self.transcription_service,
            alignment_service=self.alignment_service,
        )

    def get_reference_extraction_service(self):
        raise NotImplementedError

    def get_synthesis_service(self):
        return self.synthesis_service

    def get_whisper_model(self, model_size: str):
        return object()

    def get_diarization_pipeline(self):
        return object()


class GrpcTransportIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)
        cls._tmpdir = tempfile.TemporaryDirectory()
        artifact_root = Path(cls._tmpdir.name)
        cls._auth_metadata = (("x-dictator-token", "secret"),)
        artifact_store = LocalArtifactStore(artifact_root)
        execution_runtime = FakeRuntime()
        cls._limiter = InflightLimiter(4)
        cls.artifact_store = artifact_store
        cls.pocket = execution_runtime.pocket
        service_context = ServiceContext(
            artifact_store=artifact_store,
            execution_runtime=execution_runtime,
            metrics=MetricsRegistry(),
            limiter=cls._limiter,
            auth_token="secret",
            download_chunk_bytes=2,
            diarization_job_manager=DiarizationJobManager(
                job_store=LocalDiarizationJobStore(artifact_root / ".dictator-diarization-jobs"),
                artifact_store=artifact_store,
                execution_runtime=execution_runtime,
                max_workers=1,
                max_pending_jobs=4,
            ),
            synthesis_job_manager=SynthesisJobManager(
                job_store=LocalSynthesisJobStore(artifact_root / ".dictator-synthesis-jobs"),
                artifact_store=artifact_store,
                execution_runtime=execution_runtime,
                max_workers=1,
                max_pending_jobs=4,
            ),
        )
        cls.server = build_server(
            ServerConfig(
                artifact_root=artifact_root,
                auth_token="secret",
                max_workers=5,
                max_inflight=4,
            ),
            service_context=service_context,
        )
        port = cls.server.add_insecure_port("127.0.0.1:0")
        cls.server.start()
        cls.channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        grpc.channel_ready_future(cls.channel).result(timeout=5)
        cls.artifact_stub = artifacts_pb2_grpc.ArtifactServiceStub(cls.channel)
        cls.transcription_stub = transcription_pb2_grpc.TranscriptionServiceStub(cls.channel)
        cls.alignment_stub = alignment_pb2_grpc.AlignmentServiceStub(cls.channel)
        cls.subtitle_stub = subtitle_pb2_grpc.SubtitleServiceStub(cls.channel)
        cls.runtime_stub = runtime_pb2_grpc.RuntimeServiceStub(cls.channel)
        cls.voice_stub = voice_pb2_grpc.VoiceServiceStub(cls.channel)

    @classmethod
    def tearDownClass(cls):
        cls.channel.close()
        cls.server.stop(None)
        cls._tmpdir.cleanup()

    def _upload_artifact(self, filename: str, payload: bytes) -> str:
        def request_iter():
            yield artifacts_pb2.UploadArtifactChunk(
                metadata=artifacts_pb2.UploadArtifactMetadata(
                    filename=filename,
                    media_type="application/octet-stream",
                )
            )
            for index in range(0, len(payload), 3):
                yield artifacts_pb2.UploadArtifactChunk(content=payload[index : index + 3])

        response = self.artifact_stub.UploadArtifact(request_iter(), metadata=self._auth_metadata)
        return response.artifact.artifact_id

    def test_auth_is_required(self):
        with self.assertRaises(grpc.RpcError) as exc:
            self.runtime_stub.GetMetrics(runtime_pb2.GetMetricsRequest())
        self.assertEqual(exc.exception.code(), grpc.StatusCode.UNAUTHENTICATED)

    def test_upload_download_transcribe_align_and_metrics(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")

        download_chunks = list(
            self.artifact_stub.DownloadArtifact(
                artifacts_pb2.DownloadArtifactRequest(artifact_id=artifact_id, chunk_size=2),
                metadata=self._auth_metadata,
            )
        )
        self.assertEqual(b"".join(chunk.content for chunk in download_chunks), b"abcdef")

        transcription = self.transcription_stub.Transcribe(
            transcription_pb2.TranscribeRequest(
                audio_artifact_id=artifact_id,
                language_code="en",
                model_size="base",
                include_word_segments=True,
                autodetect_language=False,
            ),
            metadata=self._auth_metadata,
        )
        self.assertEqual(transcription.text, "hello world")
        self.assertEqual([word.content for word in transcription.words], ["hello", "world"])

        alignment = self.alignment_stub.AlignTranscript(
            alignment_pb2.AlignTranscriptRequest(
                audio_artifact_id=artifact_id,
                transcript_text="hello world",
                language_code="en",
                include_srt_text=True,
            ),
            metadata=self._auth_metadata,
        )
        self.assertEqual([word.content for word in alignment.words], ["hello", "world"])
        self.assertIn("00:00:00,000 --> 00:00:00,400", alignment.srt_text)
        self.assertTrue(alignment.srt_artifact_id)

        subtitles = self.subtitle_stub.RenderSubtitles(
            subtitle_pb2.RenderSubtitlesRequest(
                audio_artifact_id=artifact_id,
                language_code="en",
                autodetect_language=False,
                output_format=subtitle_pb2.SUBTITLE_FORMAT_SRT,
                granularity=subtitle_pb2.SUBTITLE_GRANULARITY_WORDS,
                group_size=2,
                include_srt_text=True,
            ),
            metadata=self._auth_metadata,
        )
        self.assertEqual(subtitles.mode, subtitle_pb2.SUBTITLE_MODE_TRANSCRIPTION)
        self.assertEqual(len(subtitles.cues), 1)
        self.assertEqual(subtitles.cues[0].content, "hello world")
        self.assertIn("hello world", subtitles.srt_text)
        self.assertTrue(subtitles.srt_artifact_id)

        srt_chunks = list(
            self.artifact_stub.DownloadArtifact(
                artifacts_pb2.DownloadArtifactRequest(artifact_id=alignment.srt_artifact_id, chunk_size=64),
                metadata=self._auth_metadata,
            )
        )
        self.assertIn("hello", b"".join(chunk.content for chunk in srt_chunks).decode("utf-8"))

        metrics = self.runtime_stub.GetMetrics(runtime_pb2.GetMetricsRequest(), metadata=self._auth_metadata)
        self.assertGreaterEqual(metrics.requests_total, 5)
        self.assertGreaterEqual(metrics.requests_succeeded, 5)
        self.assertGreaterEqual(metrics.bytes_received, 6)

    def test_diarize_audio_requires_the_job_rpc(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        request = transcription_pb2.DiarizeAudioRequest(
            audio_artifact_id=artifact_id,
            autodetect_language=True,
        )
        with ExitStack() as limiter_slots:
            for _ in range(self._limiter.limit):
                limiter_slots.enter_context(self._limiter.acquire())
            with self.assertRaises(grpc.RpcError) as exc:
                self.transcription_stub.DiarizeAudio(request)
            self.assertEqual(exc.exception.code(), grpc.StatusCode.UNAUTHENTICATED)

            with self.assertRaises(grpc.RpcError) as exc:
                self.transcription_stub.DiarizeAudio(
                    request,
                    metadata=self._auth_metadata,
                )
        self.assertEqual(exc.exception.code(), grpc.StatusCode.FAILED_PRECONDITION)
        self.assertEqual(
            dict(exc.exception.trailing_metadata() or ())["x-dictator-error-code"],
            "dictator.grpc.diarization.job_required",
        )

    def test_invalid_download_chunk_size_is_rejected(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        with self.assertRaises(grpc.RpcError) as exc:
            list(
                self.artifact_stub.DownloadArtifact(
                    artifacts_pb2.DownloadArtifactRequest(artifact_id=artifact_id, chunk_size=-1),
                    metadata=self._auth_metadata,
                )
            )
        self.assertEqual(exc.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_deadline_exceeded_after_backend_work(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        with self.assertRaises(grpc.RpcError) as exc:
            self.transcription_stub.Transcribe(
                transcription_pb2.TranscribeRequest(
                    audio_artifact_id=artifact_id,
                    language_code="en",
                    model_size="sleep",
                    autodetect_language=False,
                ),
                metadata=self._auth_metadata,
                timeout=0.01,
            )
        self.assertIn(
            exc.exception.code(),
            {grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.CANCELLED},
        )

    def test_pocket_voice_discovery_combines_the_engine_and_language_filters(self):
        client = SynthesisClient(self.channel, metadata=self._auth_metadata)
        pocket = voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS
        voices = client.list_synthesis_voices(synthesis_engine=pocket)
        self.assertEqual([voice.language_code for voice in voices], list(LANGUAGES))
        for voice in voices:
            self.assertEqual((voice.voice_id, voice.is_default, voice.requires_reference_audio), ("narrator", True, False))
            self.assertEqual((voice.native_sample_rate_hz, voice.default_sample_rate_hz), ((24000,), 24000))
            filtered = client.list_synthesis_voices(synthesis_engine=pocket, language_code=voice.language_code)
            self.assertEqual(filtered, (voice,))
        every_voice = client.list_synthesis_voices()
        self.assertEqual(len([voice for voice in every_voice if voice.synthesis_engine == pocket]), 4)
        self.assertEqual(client.list_synthesis_voices(synthesis_engine=pocket, language_code="de"), ())
        self.assertEqual(
            {voice.synthesis_engine for voice in client.list_synthesis_voices(language_code="ru")},
            {voice_pb2.SYNTHESIS_ENGINE_SILERO_RU, pocket},
        )

    def test_pocket_direct_requests_and_jobs_give_the_same_speech_in_four_languages(self):
        client = SynthesisClient(self.channel, metadata=self._auth_metadata)
        for language in LANGUAGES:
            with self.subTest(language=language):
                text = "\n\n".join(PASSAGES[language]["paragraphs"])
                options = {
                    "language_code": language,
                    "synthesis_engine": voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS,
                    "include_timeline": True,
                }
                direct = self.voice_stub.SynthesizeSpeech(
                    voice_pb2.SynthesizeSpeechRequest(text=text, **options), metadata=self._auth_metadata
                )
                job = client.synthesize(
                    text_artifact_id=self._upload_artifact("story.txt", text.encode()),
                    preset_speaker="narrator",
                    timeout_seconds=20,
                    poll_interval_seconds=0.05,
                    **options,
                )
                self.assertEqual(direct.chunk_count, len(PASSAGES[language]["utterances"]))
                self.assertEqual(job.chunk_count, direct.chunk_count)
                self.assertEqual(job.audio_duration_seconds, direct.audio_duration_seconds)
                self.assertEqual(
                    self.artifact_store.get_artifact(job.audio_artifact_id).sha256, direct.audio_artifact.sha256
                )
                self.assertEqual(" ".join(item.content for item in direct.timeline), " ".join(text.split()))
                self.assertEqual(direct.timeline[-1].end_seconds, direct.audio_duration_seconds)
                self.assertEqual(direct.resolved_audio_format.sample_rate_hz, 24000)

    def test_pocket_rejects_incorrect_requests_in_both_operations(self):
        started = len(self.pocket.workers)
        jobs = len(list(self.artifact_store.root_dir.glob(".dictator-synthesis-jobs/*.json")))
        for options in (
            {"text": "Hello.", "language_code": ""},
            {"text": "Hello.", "language_code": "de"},
            {"text": "", "language_code": "en"},
            {"text": "Hello.", "language_code": "en", "preset_speaker": "baya"},
            {"text": "Hello.", "language_code": "en", "speaker_artifact_id": "sample"},
            {"text": "Hello.", "language_code": "en", "speaker_transcript_text": "words"},
            {"text": "<speak>Hello.</speak>", "language_code": "en"},
            {"text": "Hello.", "language_code": "en", "max_duration_seconds": -5},
            {"text": "Hello.", "language_code": "en", "max_duration_seconds": float("nan")},
            {"text": "Hello.", "language_code": "en", "text_format": voice_pb2.SYNTHESIS_TEXT_FORMAT_SSML},
        ):
            request = voice_pb2.SynthesizeSpeechRequest(
                synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS, **options
            )
            for operation in (self.voice_stub.SynthesizeSpeech, self.voice_stub.SubmitSynthesizeSpeechJob):
                with self.subTest(options=options), self.assertRaises(grpc.RpcError) as raised:
                    operation(request, metadata=self._auth_metadata)
                self.assertEqual(raised.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual(len(self.pocket.workers), started)
        self.assertEqual(len(list(self.artifact_store.root_dir.glob(".dictator-synthesis-jobs/*.json"))), jobs)

    def test_pocket_stops_at_the_deadline_and_when_the_client_cancels(self):
        request = voice_pb2.SynthesizeSpeechRequest(
            text="\n\n".join(["One sentence."] * 50),
            language_code="en",
            synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS,
        )
        for ending in ("deadline", "cancel"):
            with self.subTest(ending=ending):
                spoken = []
                first_chunk, ended = threading.Event(), threading.Event()
                speak = self.pocket.speak

                def wait_for_the_end(language, text, should_stop):
                    spoken.append(text)
                    first_chunk.set()
                    ended.wait(5)
                    return speak(language, text, should_stop)

                stored = {path.name for path in self.artifact_store.root_dir.iterdir()}
                with patch.object(self.pocket, "speak", wait_for_the_end):
                    call = self.voice_stub.SynthesizeSpeech.future(
                        request, metadata=self._auth_metadata, timeout=0.3 if ending == "deadline" else 20
                    )
                    self.assertTrue(first_chunk.wait(5))
                    if ending == "cancel":
                        call.cancel()
                    else:
                        self.assertEqual(call.code(), grpc.StatusCode.DEADLINE_EXCEEDED)
                    time.sleep(0.2)  # The server learns about the end of the request.
                    ended.set()
                    self.wait_until(lambda: self._limiter.inflight == 0)
                self.assertEqual(len(spoken), 1)
                self.assertEqual({path.name for path in self.artifact_store.root_dir.iterdir()}, stored)

    def test_pocket_removes_speech_that_the_client_no_longer_wants(self):
        stored = {path.name for path in self.artifact_store.root_dir.iterdir()}
        finalizing, canceled = threading.Event(), threading.Event()
        finalize = self.artifact_store.finalize_artifact

        def finalize_after_cancel(reservation, **options):
            finalizing.set()
            canceled.wait(5)
            time.sleep(0.2)  # The server learns about the end of the request.
            return finalize(reservation, **options)

        with patch.object(self.artifact_store, "finalize_artifact", finalize_after_cancel):
            call = self.voice_stub.SynthesizeSpeech.future(
                voice_pb2.SynthesizeSpeechRequest(
                    text="Hello.", language_code="en", synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS
                ),
                metadata=self._auth_metadata,
            )
            self.assertTrue(finalizing.wait(5))
            call.cancel()
            canceled.set()
            self.wait_until(lambda: self._limiter.inflight == 0)
        self.assertEqual({path.name for path in self.artifact_store.root_dir.iterdir()}, stored)

    def wait_until(self, condition):
        limit = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.01)

    def test_dictation_client_returns_llm_proxy_shape(self):
        client = DictationClient(self.channel, metadata=self._auth_metadata, chunk_bytes=2)
        result = client.dictate_bytes(
            b"abcdef",
            filename="audio.webm",
            model_size="base",
            language_code="en",
            autodetect_language=False,
            include_word_segments=True,
        )
        self.assertEqual(result.text, "hello world")
        self.assertEqual(result.to_http_payload(), {"text": "hello world"})
        self.assertEqual([word["content"] for word in result.words], ["hello", "world"])

    def test_diarization_client_returns_struct_payload(self):
        client = DiarizationClient(self.channel, metadata=self._auth_metadata, chunk_bytes=2)
        result = client.diarize_bytes(
            b"abcdef",
            filename="audio.webm",
            model_size="base",
            autodetect_language=True,
            include_words=True,
            include_utterances=True,
            include_speakers=True,
            persist_json_artifact=True,
        )
        self.assertEqual(result.text, "hello again world")
        self.assertEqual(result.language_code, "en")
        self.assertEqual(result.diarization["utterances"][0]["speaker"], "S1")
        self.assertTrue(result.diarization_artifact_id)

    def test_subtitle_client_returns_grouped_srt_payload(self):
        client = SubtitleClient(self.channel, metadata=self._auth_metadata, chunk_bytes=2)
        result = client.render_bytes(
            b"abcdef",
            filename="audio.webm",
            autodetect_language=True,
            granularity="words",
            group_size=2,
            include_srt_text=True,
        )
        self.assertEqual(result.mode, "transcription")
        self.assertEqual(result.language_code, "en")
        self.assertEqual(result.cues[0]["content"], "hello world")
        self.assertIn("hello world", result.srt_text)
        self.assertTrue(result.srt_artifact_id)

    def test_alignment_client_returns_alignment_payload(self):
        client = AlignmentClient(self.channel, metadata=self._auth_metadata, chunk_bytes=2)
        result = client.align_bytes(
            b"abcdef",
            filename="audio.webm",
            transcript_text="hello world",
            language_code="en",
        )
        self.assertEqual(result.language_code, "en")
        self.assertEqual([word["content"] for word in result.words], ["hello", "world"])
        self.assertIn("00:00:00,000 --> 00:00:00,400", result.srt_text)
        self.assertIn("hello", result.srt_text)
        self.assertIn("world", result.srt_text)
        self.assertTrue(result.srt_artifact_id)

    def test_render_subtitles_uses_alignment_when_source_text_is_present(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        subtitles = self.subtitle_stub.RenderSubtitles(
            subtitle_pb2.RenderSubtitlesRequest(
                audio_artifact_id=artifact_id,
                autodetect_language=True,
                output_format=subtitle_pb2.SUBTITLE_FORMAT_SRT,
                granularity=subtitle_pb2.SUBTITLE_GRANULARITY_WORDS,
                group_size=1,
                source_text="hello world",
                include_srt_text=True,
            ),
            metadata=self._auth_metadata,
        )
        self.assertEqual(subtitles.mode, subtitle_pb2.SUBTITLE_MODE_FORCED_ALIGNMENT)
        self.assertEqual(subtitles.language_code, "en")
        self.assertEqual([cue.content for cue in subtitles.cues], ["hello", "world"])

    def test_transcribe_rejects_missing_language_mode(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        with self.assertRaises(grpc.RpcError) as exc:
            self.transcription_stub.Transcribe(
                transcription_pb2.TranscribeRequest(
                    audio_artifact_id=artifact_id,
                    model_size="base",
                ),
                metadata=self._auth_metadata,
            )
        self.assertEqual(exc.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_render_subtitles_rejects_unspecified_granularity(self):
        artifact_id = self._upload_artifact("sample.wav", b"abcdef")
        with self.assertRaises(grpc.RpcError) as exc:
            self.subtitle_stub.RenderSubtitles(
                subtitle_pb2.RenderSubtitlesRequest(
                    audio_artifact_id=artifact_id,
                    language_code="en",
                    autodetect_language=False,
                    output_format=subtitle_pb2.SUBTITLE_FORMAT_SRT,
                    group_size=1,
                ),
                metadata=self._auth_metadata,
            )
        self.assertEqual(exc.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)


if __name__ == "__main__":
    unittest.main()
