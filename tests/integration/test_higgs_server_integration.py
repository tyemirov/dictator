"""Higgs TTS 3 with a real server process, and voice cloning through gRPC with the controlled model server."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import grpc

from dictator.alignment import whisperx_backend
from dictator.runtime import (
    CanceledError,
    DependencyError,
    InflightLimiter,
    MetricsRegistry,
    ProcessingError,
    SpeechExecutionRuntime,
)
from dictator.runtime.jobs import LocalSynthesisJobStore, SynthesisJobManager
from dictator.runtime.main_process_models import MainProcessModels
from dictator.speech.v1 import alignment_pb2, alignment_pb2_grpc, voice_pb2, voice_pb2_grpc
from dictator.storage import LocalArtifactStore
from dictator.synthesis.higgs import backend, files, server
from dictator.synthesis.models import SynthesisEngine
from dictator.synthesis.service import SpeechSynthesisService
from dictator.transport.grpc.config import ServerConfig
from dictator.transport.grpc.server import build_server
from dictator.transport.grpc.services import ServiceContext
from gpu_memory_fakes import WHISPERX, Background, FakeGpu, wait_until
from higgs_fakes import controlled_command, recorded, set_behavior, tone_wav
from pocket_tts_fakes import use_real_packages

BODY = {"model": server.MODEL_NAME, "input": "Private words.", "seed": 626}


def running(process_id: int) -> bool:
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(process_id)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


class ControlledServerCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        set_behavior(self.root)

    def start(self, should_stop=lambda: False, **options):
        command = server.server_command(Path("sgl-omni"), self.root / "model", "1GiB")
        started = server.HiggsServer(controlled_command(self.root, command), os.environ, should_stop, **options)
        self.addCleanup(started.close)
        return started

    def assert_no_process_remains(self):
        for start in recorded(self.root, "starts"):
            wait_until(lambda: not running(start["child"]))


class HiggsServerIntegrationTests(ControlledServerCase):
    def test_a_server_speaks_and_stops_with_its_children(self):
        started = self.start()
        self.assertTrue(started.alive)
        self.assertEqual(started.speak(BODY)[:4], b"RIFF")
        (start,) = recorded(self.root, "starts")
        options = start["options"]
        self.assertEqual(options[0], "serve")
        self.assertEqual(options[options.index("--host") + 1], "127.0.0.1")
        self.assertEqual(options[options.index("--tts_engine.engine.max_running_requests") + 1], "1")
        self.assertTrue(running(start["child"]))
        started.close()
        started.close()
        self.assertFalse(started.alive)
        self.assert_no_process_remains()

    def test_a_server_that_is_not_ready_gives_a_typed_error(self):
        for behavior, cause in (
            ({"start_exit": 3}, "stopped with code 3 during its start"),
            ({"healthy": False}, "was not ready in time"),
            ({"models_status": 500}, "was not ready in time"),
        ):
            set_behavior(self.root, **behavior)
            with self.subTest(cause=cause), self.assertLogs(level="ERROR") as logs:
                with self.assertRaisesRegex(DependencyError, cause) as error:
                    self.start(start_timeout_seconds=2.0)
                self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.model_load_failed")
                self.assertIn("loading the model", logs.output[0])
        self.assert_no_process_remains()

    def test_a_server_with_another_model_is_refused(self):
        set_behavior(self.root, model_name="other")
        with self.assertRaisesRegex(DependencyError, r"has the models \['other'\]"):
            self.start()
        self.assert_no_process_remains()

    def test_a_missing_program_gives_a_typed_error(self):
        with self.assertRaises(DependencyError) as error:
            server.HiggsServer([str(self.root / "missing")], os.environ)
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.server_missing")

    def test_a_stop_ends_the_start(self):
        set_behavior(self.root, start_seconds=30)
        with self.assertRaises(CanceledError):
            self.start(lambda: bool(recorded(self.root, "starts")))
        self.assert_no_process_remains()

    def test_a_server_that_ends_during_a_request_is_closed(self):
        started = self.start()
        set_behavior(self.root, exit=True)
        with self.assertRaises(ProcessingError) as error:
            started.speak(BODY)
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.server_stopped")
        self.assertFalse(started.alive)
        self.assert_no_process_remains()

    def test_a_refused_chunk_closes_only_an_unhealthy_server(self):
        started = self.start()
        for healthy in (True, False):
            set_behavior(self.root, status=500, healthy=healthy)
            with self.subTest(healthy=healthy), self.assertRaisesRegex(ProcessingError, "HTTP status 500") as error:
                started.speak(BODY)
            self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.generation_failed")
            self.assertNotIn("Private", str(error.exception))
            self.assertEqual(started.alive, healthy)

    def test_a_stop_closes_the_connection_and_keeps_the_server(self):
        started = self.start()
        set_behavior(self.root, wait=True)
        with self.assertRaises(CanceledError):
            started.speak(BODY, lambda: bool(recorded(self.root, "requests")))
        wait_until(lambda: recorded(self.root, "disconnects"))
        self.assertEqual(recorded(self.root, "disconnects"), [True])
        self.assertTrue(started.alive)

    def test_a_server_that_does_not_answer_is_closed(self):
        started = self.start()
        set_behavior(self.root, wait=True)
        with patch.object(server, "REPLY_TIMEOUT_SECONDS", 0.0):
            with self.assertRaisesRegex(ProcessingError, "did not answer in time"):
                started.speak(BODY)
        self.assertFalse(started.alive)

    def test_a_group_that_ignores_the_first_signal_is_killed(self):
        program = (
            "import signal, sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "import runpy; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        command = server.server_command(Path("sgl-omni"), self.root / "model", "1GiB")
        python, *arguments = controlled_command(self.root, command)
        started = server.HiggsServer([python, "-c", program, *arguments], os.environ)
        with patch.object(server, "STOP_TIMEOUT_SECONDS", 0.5):
            started.close()
        self.assertFalse(running(started._process.pid))
        self.assert_no_process_remains()

    def test_the_children_that_the_container_process_inherits_are_reaped(self):
        started = self.start()
        with patch.object(server.os, "waitpid", side_effect=[(5, 0), (6, 0), (0, 0)]) as reap:
            started._reap_children()
        self.assertEqual(reap.call_count, 3)
        self.assertEqual(reap.call_args.args[0], -started._process.pid)

    def test_termination_signals_stop_the_server_and_do_not_wait_for_jobs(self):
        program = (
            "import os, sys, time\n"
            "from concurrent.futures import ThreadPoolExecutor\n"
            "from pathlib import Path\n"
            "from dictator.runtime.termination import exit_on_termination\n"
            "from dictator.synthesis.higgs import server\n"
            "from higgs_fakes import controlled_command\n"
            "exit_on_termination()\n"
            "command = server.server_command(Path('sgl-omni'), Path('model'), '1GiB')\n"
            "started = server.HiggsServer(controlled_command(Path(sys.argv[1]), command), os.environ)\n"
            "jobs = ThreadPoolExecutor(1)\n"
            "for _ in range(3):\n"
            "    jobs.submit(time.sleep, 60)\n"
            "print('ready', flush=True)\n"
            "time.sleep(60)\n"
        )
        environment = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        with subprocess.Popen(
            [sys.executable, "-c", program, str(self.root)], env=environment, stdout=subprocess.PIPE, text=True
        ) as dictator:
            self.assertEqual(dictator.stdout.readline(), "ready\n")
            dictator.terminate()
            dictator.terminate()
            self.assertEqual(dictator.wait(20), 143)
        self.assert_no_process_remains()

    def test_a_group_that_does_not_stop_is_written_to_the_log(self):
        started = self.start()
        with patch.object(started, "_group_ended", return_value=False), self.assertLogs(level="ERROR") as logs:
            started.close()
        self.assertIn("did not stop", logs.output[0])
        started._process.wait(5)
        self.assert_no_process_remains()


class HiggsGrpcIntegrationTests(ControlledServerCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)

    def setUp(self):
        super().setUp()
        self.gpu = FakeGpu()
        self.coordinator = self.gpu.coordinator()
        self.start_server = self.start
        self.check_files = lambda: None
        self.engine = backend.HiggsTTS3Backend(
            check_files=lambda: self.check_files(), start=lambda: self.start_server(), gpu_memory=self.coordinator
        )
        synthesis = SpeechSynthesisService({SynthesisEngine.HIGGS_TTS3: self.engine})
        speech_runtime = SpeechExecutionRuntime()
        self.models = MainProcessModels(self.coordinator, release_memory=lambda: None)
        speech_runtime._main_process_models = self.models
        alignment = speech_runtime.get_alignment_service()
        runtime = SimpleNamespace(get_synthesis_service=lambda: synthesis, get_alignment_service=lambda: alignment)
        self.store = LocalArtifactStore(self.root / "artifacts")
        self.speaker = self.store.write_artifact([tone_wav(1.0)], filename="speaker.wav", media_type="audio/wav")
        self.jobs = SynthesisJobManager(
            job_store=LocalSynthesisJobStore(self.root / "jobs"),
            artifact_store=self.store,
            execution_runtime=runtime,
            max_workers=1,
            max_pending_jobs=4,
        )
        context = ServiceContext(
            artifact_store=self.store,
            execution_runtime=runtime,
            metrics=MetricsRegistry(),
            limiter=InflightLimiter(4),
            auth_token="secret",
            download_chunk_bytes=1024,
            synthesis_job_manager=self.jobs,
        )
        grpc_server = build_server(
            ServerConfig(artifact_root=self.root / "artifacts", auth_token="secret"), service_context=context
        )
        port = grpc_server.add_insecure_port("127.0.0.1:0")
        grpc_server.start()
        self.addCleanup(lambda: grpc_server.stop(None).wait())
        channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        self.addCleanup(channel.close)
        self.voice = voice_pb2_grpc.VoiceServiceStub(channel)
        self.alignment = alignment_pb2_grpc.AlignmentServiceStub(channel)
        self.options = {"metadata": (("x-dictator-token", "secret"),)}

    def request(self, **changes):
        values = dict(
            speaker_artifact_id=self.speaker.artifact_id,
            speaker_transcript_text="Words of the speaker.",
            text="Good evening, my friends.",
            language_code="en",
            synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_HIGGS_TTS3,
        )
        return voice_pb2.SynthesizeSpeechRequest(**{**values, **changes})

    def synthesize(self, **changes):
        return self.voice.SynthesizeSpeech(self.request(**changes), timeout=60, **self.options)

    def job(self, **changes):
        job_id = self.voice.SubmitSynthesizeSpeechJob(self.request(**changes), **self.options).job_id
        finished = (voice_pb2.SYNTHESIS_JOB_STATE_SUCCEEDED, voice_pb2.SYNTHESIS_JOB_STATE_FAILED)

        def read():
            return self.voice.GetSynthesizeSpeechJob(
                voice_pb2.GetSynthesizeSpeechJobRequest(job_id=job_id), **self.options
            )

        wait_until(lambda: read().state in finished, 30)
        return read()

    def assert_error(self, status, code, call):
        with self.assertRaises(grpc.RpcError) as error:
            call()
        self.assertEqual(error.exception.code(), status, error.exception.details())
        self.assertEqual(dict(error.exception.trailing_metadata()).get("x-dictator-error-code"), code)

    def test_a_voice_clone_and_a_job_give_audio(self):
        response = self.synthesize(include_timeline=True)
        self.assertEqual(response.resolved_audio_format.sample_rate_hz, 24_000)
        self.assertEqual(response.audio_artifact.audio_metadata.codec, "pcm_s16le")
        self.assertEqual(response.timeline[0].content, "Good evening, my friends.")
        job = self.job(synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_UNSPECIFIED)
        self.assertEqual(job.state, voice_pb2.SYNTHESIS_JOB_STATE_SUCCEEDED)
        self.assertEqual(len(recorded(self.root, "starts")), 1)
        self.assertEqual(self.engine._leases, 0)

    def test_controls_reach_only_the_target_and_timelines_keep_the_words(self):
        sentences = ["<|emotion:awe|>“A star!”", "<|style:whispering|>Wait, <|prosody:pause|><|sfx:cough|>Ahem, go."]
        expected = ["“A star!”", "Wait, Ahem, go."]
        markup = " ".join(sentences)
        options = dict(text_format=voice_pb2.SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS, include_timeline=True)
        response = self.synthesize(text=markup, **options)
        self.assertEqual([segment.content for segment in response.timeline], expected)
        artifact = self.store.write_artifact([markup.encode()], filename="reading.txt", media_type="text/plain")
        job = self.job(text="", text_artifact_id=artifact.artifact_id, **options)
        self.assertEqual(job.state, voice_pb2.SYNTHESIS_JOB_STATE_SUCCEEDED)
        for result in (response, job):
            timeline = json.loads(self.store.read_text(result.timeline_artifact_id))
            self.assertEqual([segment["content"] for segment in timeline["textSegments"]], expected)
            self.assertNotIn("<|", json.dumps(timeline))
        requests = recorded(self.root, "requests")
        self.assertEqual([request["input"] for request in requests], sentences * 2)
        self.assertEqual({request["ref_text"] for request in requests}, {"Words of the speaker."})

    def test_bad_controls_are_refused_before_a_job_or_model_starts(self):
        for changes, code in (
            ({"text": "A <|emotion:awe|>star!"}, "control_placement"),
            ({"text": "<|emotion:wrong|>Speak."}, "control_unknown"),
            ({"speaker_transcript_text": "<|style:whispering|>Read."}, "control_token_unsupported"),
            ({"synthesis_engine": voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS}, "control_format_unsupported"),
        ):
            request = self.request(text_format=voice_pb2.SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS, **changes)
            for method in (self.voice.SynthesizeSpeech, self.voice.SubmitSynthesizeSpeechJob):
                with self.subTest(changes=changes, method=method):
                    self.assert_error(
                        grpc.StatusCode.INVALID_ARGUMENT, f"dictator.synthesis.higgs_tts3.{code}",
                        lambda: method(request, **self.options),
                    )
        self.assertEqual(recorded(self.root, "starts"), [])

    def test_the_retired_engine_and_invalid_input_are_refused(self):
        higgs = "dictator.synthesis.higgs_tts3"
        for changes, code in (
            ({"synthesis_engine": 1}, "dictator.grpc.voice.synthesis_engine_required"),
            ({"speaker_artifact_id": ""}, "dictator.grpc.voice.speaker_artifact_required"),
            ({"speaker_transcript_text": ""}, f"{higgs}.reference_text_required"),
            ({"text": "<|emotion:anger|> Hello"}, f"{higgs}.control_token_unsupported"),
            ({"language_code": "tlh"}, f"{higgs}.language_unsupported"),
            ({"preset_speaker": "narrator"}, f"{higgs}.speaker_unsupported"),
            ({"text_format": voice_pb2.SYNTHESIS_TEXT_FORMAT_SSML}, f"{higgs}.ssml_unsupported"),
        ):
            for method in (self.voice.SynthesizeSpeech, self.voice.SubmitSynthesizeSpeechJob):
                with self.subTest(changes=changes):
                    self.assert_error(
                        grpc.StatusCode.INVALID_ARGUMENT, code, lambda: method(self.request(**changes), **self.options)
                    )
        self.assertEqual(recorded(self.root, "starts"), [])

    def test_a_reference_without_audio_is_refused(self):
        code = "dictator.synthesis.higgs_tts3.reference_audio_invalid"
        empty = self.store.write_artifact([tone_wav(0.0)], filename="empty.wav", media_type="audio/wav")
        self.assert_error(
            grpc.StatusCode.INVALID_ARGUMENT, code, lambda: self.synthesize(speaker_artifact_id=empty.artifact_id)
        )
        self.assertEqual(self.job(speaker_artifact_id=empty.artifact_id).error_code, code)
        self.assertEqual(recorded(self.root, "starts"), [])

    def test_a_cancellation_and_a_deadline_stop_the_generation(self):
        self.synthesize()
        set_behavior(self.root, wait=True)
        call = self.voice.SynthesizeSpeech.future(self.request(), **self.options)
        wait_until(lambda: len(recorded(self.root, "requests")) == 2)
        call.cancel()
        wait_until(lambda: len(recorded(self.root, "disconnects")) == 1)
        with self.assertRaises(grpc.RpcError) as error:
            self.voice.SynthesizeSpeech(self.request(), timeout=1.0, **self.options)
        self.assertEqual(error.exception.code(), grpc.StatusCode.DEADLINE_EXCEEDED)
        wait_until(lambda: recorded(self.root, "disconnects") == [True, True])
        wait_until(lambda: self.engine._leases == 0)
        set_behavior(self.root)
        self.synthesize()
        self.assertEqual(len(recorded(self.root, "starts")), 1)

    def test_a_server_that_ends_gives_an_error_and_the_next_request_succeeds(self):
        self.synthesize()
        set_behavior(self.root, exit=True)
        code = "dictator.synthesis.higgs_tts3.server_stopped"
        self.assert_error(grpc.StatusCode.INTERNAL, code, self.synthesize)
        set_behavior(self.root)
        self.synthesize()
        self.assertEqual(len(recorded(self.root, "starts")), 2)

    def test_invalid_audio_gives_an_error(self):
        code = "dictator.synthesis.higgs_tts3.audio_invalid"
        for behavior in ({"damaged": True}, {"sample_rate": 16_000}):
            set_behavior(self.root, **behavior)
            with self.subTest(behavior=behavior):
                self.assert_error(grpc.StatusCode.INTERNAL, code, self.synthesize)
        self.assertEqual(self.job().error_code, code)

    def test_a_missing_model_gives_an_error_and_the_service_continues(self):
        self.check_files = lambda: files.check_model_files(self.root / "model", files.model_files())
        code = "dictator.synthesis.higgs_tts3.model_missing"
        self.assert_error(grpc.StatusCode.FAILED_PRECONDITION, code, self.synthesize)
        self.assertEqual(self.job().error_code, code)
        self.check_files = lambda: None
        self.synthesize()

    def test_the_server_stops_for_a_different_model_and_starts_again(self):
        self.synthesize()
        self.gpu.free_mib = 1_000

        def load():
            with self.coordinator.resident_load(WHISPERX):
                pass

        loading = Background(load)
        wait_until(lambda: not self.engine.loaded_models())
        self.gpu.free_mib = 24_000
        loading.finish()
        self.assert_no_process_remains()
        self.synthesize()
        self.assertEqual(len(recorded(self.root, "starts")), 2)

    def test_an_idle_alignment_model_unloads_for_a_voice_clone(self):
        alignment_module = SimpleNamespace(
            load_align_model=lambda **_options: ("model", {}),
            align=lambda *_arguments, **_options: {"segments": [{"words": [{"word": "hello", "start": 0.0, "end": 0.4}]}]},
        )
        audio_module = SimpleNamespace(SAMPLE_RATE=16_000, load_audio=lambda _path: [0.0] * 16_000)
        request = alignment_pb2.AlignTranscriptRequest(
            audio_artifact_id=self.speaker.artifact_id, transcript_text="hello", language_code="en"
        )
        with (
            patch.object(whisperx_backend, "load_whisperx_alignment_modules", return_value=(alignment_module, audio_module)),
            patch.object(whisperx_backend, "resolve_device", return_value="cuda"),
        ):
            self.alignment.AlignTranscript(request, **self.options)
        self.assertEqual([loaded.model for loaded in self.models.loaded_models()], [WHISPERX])
        self.gpu.free_mib = 13_000
        self.models._release_memory = lambda: setattr(self.gpu, "free_mib", 24_000)
        self.synthesize()
        self.assertEqual(self.models.loaded_models(), ())

    def test_insufficient_memory_gives_a_typed_error_for_synthesis_and_alignment(self):
        self.gpu.free_mib = 0
        code = "dictator.runtime.gpu_memory_unavailable"
        self.assert_error(grpc.StatusCode.FAILED_PRECONDITION, code, self.synthesize)
        audio_module = SimpleNamespace(SAMPLE_RATE=16_000, load_audio=lambda _path: [0.0] * 16_000)
        with (
            patch.object(whisperx_backend, "load_whisperx_alignment_modules", return_value=(object(), audio_module)),
            patch.object(whisperx_backend, "resolve_device", return_value="cuda"),
        ):
            request = alignment_pb2.AlignTranscriptRequest(
                audio_artifact_id=self.speaker.artifact_id, transcript_text="hello", language_code="en"
            )
            self.assert_error(
                grpc.StatusCode.FAILED_PRECONDITION,
                code,
                lambda: self.alignment.AlignTranscript(request, **self.options),
            )


if __name__ == "__main__":
    unittest.main()
