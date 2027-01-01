"""Tests for the Higgs TTS 3 engine with a server object that needs no model."""

from __future__ import annotations

import base64
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import tracemalloc
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
import wave

import numpy as np

from dictator.runtime import CanceledError, DependencyError, ProcessingError, ValidationError
from dictator.runtime.gpu_memory import HIGGS_TTS3, POCKET_TTS
from dictator.storage import LocalArtifactStore
from dictator.synthesis import workflow
from dictator.synthesis.higgs import audio, backend, files, server, text
from dictator.synthesis.models import SynthesisEngine, SynthesisRequest, SynthesisTextFormat
from scripts import prepare_higgs_model

from gpu_memory_fakes import Background, FakeGpu, FakePool, wait_until
from higgs_fakes import tone_wav
from pocket_tts_fakes import coordinator_without_gpu, use_real_packages


class FakeServer:
    """Answers with a tone. The tests can set the content for each seed or hold the answer."""

    def __init__(self):
        self.bodies = []
        self.alive = True
        self.closed = False
        self.content = {}
        self.hold = None

    def speak(self, body, should_stop):
        self.bodies.append(body)
        if self.hold is not None:
            self.hold.wait(5)
        return self.content.get(body["seed"], tone_wav(1.0))

    def close(self):
        self.closed, self.alive = True, False


class TextTests(unittest.TestCase):
    def chunks(self, language, words):
        return [chunk.text for chunk in text.pack_chunks(language, words)]

    def test_complete_sentences_fill_a_chunk(self):
        sentence = "The river moved slowly past the old mill. "
        chunks = self.chunks("en", sentence * 20)
        self.assertTrue(all(len(chunk) <= text.CHUNK_CHARACTERS and chunk.endswith(".") for chunk in chunks))
        self.assertEqual(" ".join(chunks), (sentence * 20).strip())
        self.assertLess(len(chunks), 5)

    def test_a_long_sentence_splits_after_a_clause_then_at_a_space_then_at_the_limit(self):
        clause = "a" * 250 + ", " + "b" * 250 + "."
        self.assertEqual(self.chunks("en", clause), ["a" * 250 + ",", "b" * 250 + "."])
        self.assertEqual(self.chunks("en", "a" * 250 + " " + "b" * 250), ["a" * 250, "b" * 250])
        self.assertEqual([len(chunk) for chunk in self.chunks("en", "a" * 900)], [400, 400, 100])
        self.assertEqual([len(chunk) for chunk in self.chunks("en", "a" * 401 + " ")], [400, 1])

    def test_syllable_scripts_have_shorter_chunks_and_more_tokens(self):
        sentence = "川は古い水車小屋のそばをゆっくりと流れていた。"
        chunks = self.chunks("ja-JP", sentence * 12)
        self.assertTrue(all(len(chunk) <= text.SYLLABLE_CHUNK_CHARACTERS for chunk in chunks))
        self.assertEqual("".join(chunks).replace(" ", ""), sentence * 12)
        self.assertEqual(text.token_limit("zh", "字" * 100), 1200)
        self.assertEqual(text.token_limit("en", "a" * 100), 400)
        self.assertEqual(text.token_limit("en", "a"), text.MINIMUM_TOKEN_LIMIT)

    def test_control_tokens_are_found(self):
        self.assertTrue(text.has_control_token("Hello <|emotion:anger|> there"))
        self.assertFalse(text.has_control_token("a < b | c > d"))


class AudioTests(unittest.TestCase):
    def test_a_valid_file_gives_its_samples(self):
        samples = audio.read_speech(tone_wav(0.5))
        self.assertEqual((len(samples), samples.dtype), (12_000, np.dtype("<i2")))

    def test_other_content_is_refused(self):
        stereo = io.BytesIO()
        with wave.open(stereo, "wb") as recording:
            recording.setparams((2, 2, 24_000, 0, "NONE", ""))
            recording.writeframes(bytes(400))
        for content, cause in (
            (b"not audio", "not a WAV file"),
            (b"", "not a WAV file"),
            (tone_wav(0.5, sample_rate=16_000), r"\(16000, 1, 2\)"),
            (stereo.getvalue(), r"\(24000, 2, 2\)"),
            (tone_wav(0.0), "is empty"),
            (tone_wav(0.5)[:-1], "has 23999 bytes of 24000"),
            (tone_wav(0.5)[:-1000], "has 23000 bytes of 24000"),
        ):
            with self.subTest(cause=cause), self.assertRaisesRegex(ProcessingError, cause) as error:
                audio.read_speech(content)
            self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.audio_invalid")

    def test_silence_and_the_token_limit_are_defects(self):
        self.assertIsNone(audio.speech_defect(audio.read_speech(tone_wav(3.0, silence_seconds=1.5)), 200))
        self.assertIn("2.5 s of silence", audio.speech_defect(audio.read_speech(tone_wav(3.0, silence_seconds=2.5)), 200))
        self.assertIn("token limit", audio.speech_defect(audio.read_speech(tone_wav(7.5)), 200))


class SessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.speaker = Path(temporary.name) / "speaker.wav"
        self.speaker.write_bytes(tone_wav(1.0, sample_rate=48_000))
        self.servers = []
        self.start_error = None
        self.start_hold = None
        self.check_files = MagicMock()

    def start(self):
        if self.start_hold is not None:
            self.start_hold.wait(5)
        if self.start_error is not None:
            raise self.start_error
        self.servers.append(FakeServer())
        return self.servers[-1]

    def backend(self, gpu_memory=None):
        return backend.HiggsTTS3Backend(
            check_files=self.check_files, start=self.start, gpu_memory=gpu_memory or coordinator_without_gpu()
        )

    def request(self):
        return SynthesisRequest(
            engine=SynthesisEngine.HIGGS_TTS3,
            speaker_wav=self.speaker,
            text="",
            language_code="en",
            cap_seconds=None,
            speaker_transcript_text=" Words of\nthe speaker. ",
        )

    def test_a_chunk_uses_the_reference_and_the_qualified_settings(self):
        session = self.backend().open_session(self.request())
        chunk = session.synthesise_chunk("Good\n evening.")
        self.assertEqual((chunk.sample_rate, chunk.duration_seconds, chunk.samples.dtype), (24_000, 1.0, np.float32))
        self.assertLessEqual(float(np.abs(chunk.samples).max()), 1.0)
        (body,) = self.servers[0].bodies
        reference = body.pop("ref_audio")
        self.assertEqual(
            body,
            {
                "model": "higgs-tts-3",
                "input": "Good evening.",
                "ref_text": "Words of the speaker.",
                "response_format": "wav",
                "max_new_tokens": 200,
                "seed": 626,
                "temperature": 1.0,
                "top_k": 50,
            },
        )
        prefix = "data:audio/wav;base64,"
        self.assertTrue(reference.startswith(prefix))
        with wave.open(io.BytesIO(base64.b64decode(reference[len(prefix) :]))) as recording:
            self.assertEqual((recording.getframerate(), recording.getnchannels()), (24_000, 1))
            samples = np.frombuffer(recording.readframes(recording.getnframes()), dtype="<i2")
        self.assertEqual(len(samples), 36_000)
        self.assertGreater(np.abs(samples[23_000:24_000]).max(), 0)
        self.assertFalse(samples[24_000:].any(), "the reference must end with 0.5 s of silence")

    def test_a_defect_gives_a_new_attempt_with_the_next_seed(self):
        session = self.backend().open_session(self.request())
        self.servers[0].content = {626: tone_wav(1.0, silence_seconds=3.0), 627: tone_wav(9.0)}
        with self.assertLogs(level="WARNING") as logs:
            chunk = session.synthesise_chunk("Good evening.")
        self.assertEqual([body["seed"] for body in self.servers[0].bodies], [626, 627, 628])
        self.assertEqual(chunk.duration_seconds, 1.0)
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("Good evening", "".join(logs.output))

    def test_controlled_retries_keep_the_target_words_and_token_budget(self):
        request = replace(self.request(), text_format=SynthesisTextFormat.HIGGS_CONTROL_TOKENS)
        session = self.backend().open_session(request)
        self.addCleanup(session.close)
        words = "She stood at the open gate and listened for the steps of her friend."
        target = "<|emotion:awe|>" + words.replace("and", "<|prosody:pause|> and")
        chunk, = session.build_chunks(target)
        self.assertEqual(session.refine_chunk(chunk), (chunk,))
        self.assertEqual(chunk.timeline_text, words)
        self.servers[0].content = {626: tone_wav(0.5, silence_seconds=3.0)}
        with self.assertLogs(level="WARNING"):
            session.synthesise_chunk(chunk.text)
        requests = self.servers[0].bodies
        self.assertEqual([body["seed"] for body in requests], [626, 627])
        for body in requests:
            self.assertEqual(body["input"], target)
            self.assertEqual(body["max_new_tokens"], text.token_limit("en", words))
            self.assertEqual(body["ref_text"], "Words of the speaker.")

    def test_a_direct_plain_chunk_cannot_send_a_control_to_the_model(self):
        session = self.backend().open_session(self.request())
        self.addCleanup(session.close)
        with self.assertRaises(ValidationError) as caught:
            session.synthesise_chunk("<|emotion:awe|>Look!")
        self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_token_unsupported")
        self.assertEqual(self.servers[0].bodies, [])

    def test_a_chunk_that_is_never_complete_gives_a_typed_error(self):
        session = self.backend().open_session(self.request())
        self.servers[0].content = dict.fromkeys(range(626, 630), tone_wav(9.0))
        with self.assertLogs(level="WARNING"), self.assertRaises(ProcessingError) as error:
            session.synthesise_chunk("Good evening.")
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.speech_incomplete")
        self.assertEqual(len(self.servers[0].bodies), 4)

    def test_a_chunk_splits_between_its_sentences(self):
        session = self.backend().open_session(self.request())
        (chunk,) = session.build_chunks("One. Two. Three.")
        parts = session.refine_chunk(chunk)
        self.assertEqual([part.text for part in parts], ["One.", "Two. Three."])
        self.assertEqual(session.refine_chunk(parts[0]), (parts[0],))

    def test_an_unreadable_reference_gives_an_input_error_before_the_start(self):
        self.speaker.write_bytes(b"not audio")
        with self.assertRaises(ValidationError) as error:
            self.backend().open_session(self.request())
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.reference_audio_invalid")
        self.assertEqual(self.servers, [])

    def test_a_reference_without_audio_gives_an_input_error_before_the_start(self):
        self.speaker.write_bytes(tone_wav(0.0))
        with self.assertRaises(ValidationError) as error:
            self.backend().open_session(self.request())
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.reference_audio_invalid")
        self.assertIn("contains no audio", str(error.exception))
        self.assertEqual(self.servers, [])

    def test_a_long_reference_gives_an_input_error_before_the_start(self):
        self.speaker.write_bytes(tone_wav(30.5))
        with self.assertRaises(ValidationError) as error:
            self.backend().open_session(self.request())
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.reference_audio_too_long")
        self.assertIn("has 30.5 s", str(error.exception))
        self.assertEqual(self.servers, [])
        self.speaker.write_bytes(tone_wav(30.0))
        self.backend().open_session(self.request())
        self.assertEqual(len(self.servers), 1)

    def test_a_long_reference_is_refused_before_its_samples_are_in_memory(self):
        self.speaker.write_bytes(tone_wav(600.0))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with self.assertRaises(ValidationError):
            self.backend().open_session(self.request())
        _, peak_bytes = tracemalloc.get_traced_memory()
        self.assertLess(peak_bytes, 5_000_000, "the samples of the reference use 28.8 MB")

    def test_simultaneous_requests_share_one_server_and_speak_one_chunk_at_a_time(self):
        self.start_hold = threading.Event()
        engine = self.backend()
        openings = [Background(engine.open_session, self.request()) for _ in range(3)]
        wait_until(lambda: engine._leases >= 1)
        self.start_hold.set()
        sessions = [opening.finish() for opening in openings]
        self.assertEqual(len(self.servers), 1)
        shared = self.servers[0]
        shared.hold = threading.Event()
        speeches = [Background(session.synthesise_chunk, "Good evening.") for session in sessions]
        wait_until(lambda: shared.bodies)
        threading.Event().wait(0.1)
        self.assertEqual(len(shared.bodies), 1)
        shared.hold.set()
        for speech in speeches:
            speech.finish()
        self.assertEqual(len(shared.bodies), 3)

    def test_the_server_can_stop_only_without_an_open_session(self):
        engine = self.backend()
        self.assertEqual(engine.loaded_models(), ())
        session = engine.open_session(self.request())
        (process,) = engine.loaded_models()
        self.assertEqual((process.model, process.idle), (HIGGS_TTS3, False))
        self.assertFalse(engine.unload_idle_model(process.handle))
        session.close()
        self.assertTrue(engine.loaded_models()[0].idle)
        self.assertFalse(engine.unload_idle_model(object()))
        self.assertTrue(engine.unload_idle_model(process.handle))
        self.assertTrue(self.servers[0].closed)
        self.assertEqual(engine.loaded_models(), ())
        engine.open_session(self.request())
        self.assertEqual(len(self.servers), 2)

    def test_a_server_that_stopped_gives_an_error_and_the_next_request_starts_a_new_one(self):
        engine = self.backend()
        session = engine.open_session(self.request())
        self.servers[0].alive = False
        with self.assertRaises(ProcessingError) as error:
            session.synthesise_chunk("Good evening.")
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.server_stopped")
        session.close()
        engine.open_session(self.request()).synthesise_chunk("Good evening.")
        self.assertTrue(self.servers[0].closed)
        self.assertEqual(len(self.servers), 2)

    def test_a_failed_start_gives_its_error_and_a_later_request_tries_again(self):
        engine = self.backend()
        self.start_error = DependencyError("code", "no model")
        with self.assertRaisesRegex(DependencyError, "no model"):
            engine.open_session(self.request())
        self.assertEqual((engine._leases, engine.loaded_models()), (0, ()))
        self.start_error = None
        engine.open_session(self.request())
        self.assertEqual(len(self.servers), 1)

    def test_a_canceled_start_continues_for_the_next_request(self):
        engine = self.backend()
        self.start_hold = threading.Event()
        with self.assertRaises(CanceledError):
            engine.open_session(self.request(), lambda: True)
        self.assertEqual(engine._leases, 0)
        self.start_hold.set()
        engine.open_session(self.request())
        self.assertEqual(len(self.servers), 1)

    def test_insufficient_memory_gives_a_typed_error_and_ends_the_turn(self):
        gpu = FakeGpu(free_mib=1_000)
        engine = self.backend(gpu.coordinator())
        with self.assertRaises(DependencyError) as error:
            engine.open_session(self.request())
        self.assertEqual(error.exception.code, "dictator.runtime.gpu_memory_unavailable")
        gpu.free_mib = 24_000
        engine.open_session(self.request())
        self.assertEqual(len(self.servers), 1)

    def test_a_missing_model_does_not_stop_another_model(self):
        gpu = FakeGpu()
        coordinator = gpu.coordinator()
        workers = FakePool(gpu, POCKET_TTS)
        coordinator.add_pool(workers)
        workers.add("worker", 1.0)
        gpu.free_mib = 13_800
        self.check_files.side_effect = DependencyError("code", "model file is missing")
        engine = self.backend(coordinator)
        with self.assertRaisesRegex(DependencyError, "model file is missing"):
            engine.open_session(self.request())
        self.assertEqual((workers.stopped, engine._leases), ([], 0))
        self.check_files.side_effect = None
        engine.open_session(self.request())
        self.assertEqual(workers.stopped, ["worker"])

    def test_a_new_start_waits_for_the_memory_of_the_stopped_server(self):
        gpu = FakeGpu()
        engine = self.backend(gpu.coordinator())
        engine.open_session(self.request()).close()
        self.servers[0].alive = False
        gpu.free_mib = 10_000
        self.servers[0].close = threading.Timer(0.3, setattr, (gpu, "free_mib", 24_000)).start
        with self.assertLogs(level="INFO") as logs:
            engine.open_session(self.request())
        self.assertEqual((gpu.free_mib, len(self.servers)), (24_000, 2))
        self.assertIn("stopped gpu model higgs_tts3: it stopped during a request", logs.output[0])

    def test_a_request_that_waits_for_the_speech_of_another_can_stop(self):
        engine = self.backend()
        first, stopped = engine.open_session(self.request()), threading.Event()
        second = engine.open_session(self.request(), stopped.is_set)
        self.servers[0].hold = threading.Event()
        speaking = Background(first.synthesise_chunk, "Good evening.")
        wait_until(lambda: self.servers[0].bodies)
        waiting = Background(second.synthesise_chunk, "Good night.")
        stopped.set()
        with self.assertRaises(CanceledError):
            waiting.finish()
        self.servers[0].hold.set()
        speaking.finish()
        self.assertEqual(len(self.servers[0].bodies), 1)


class ModelFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        digest = hashlib.sha256(b"weights").hexdigest()
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(
            json.dumps(
                {
                    "repository": "owner/model",
                    "revision": "abc",
                    "files": {"config.json": {"size": 2}, "model.safetensors": {"size": 7, "sha256": digest}},
                }
            )
        )
        self.files = files.model_files(self.catalog)
        self.directory = self.root / "model"

    def download(self, url, path):
        Path(path).write_bytes(b"{}" if url.endswith("config.json") else b"weights")

    def install(self, download):
        hub = SimpleNamespace(download_url_to_file=MagicMock(side_effect=download))
        with patch.dict(sys.modules, {"torch": SimpleNamespace(hub=hub)}):
            prepare_higgs_model.install_model(self.directory, self.files)
        return [Path(call.args[1]).name for call in hub.download_url_to_file.call_args_list]

    def test_the_catalog_pins_a_revision(self):
        self.assertEqual(self.files[0].url, "https://huggingface.co/owner/model/resolve/abc/config.json")
        pinned = {item.name: item for item in files.model_files()}
        self.assertEqual(pinned["model.safetensors"].size, 9_309_834_930)
        self.assertIsNotNone(pinned["model.safetensors"].sha256)

    def test_the_command_downloads_only_missing_and_damaged_files(self):
        self.assertEqual(self.install(self.download), ["config.json", "model.safetensors"])
        self.assertEqual(self.install(self.download), [])
        (self.directory / "model.safetensors").write_bytes(b"WEIGHTS")
        self.assertEqual(self.install(self.download), ["model.safetensors"])

    def test_a_damaged_download_is_refused(self):
        with self.assertRaisesRegex(DependencyError, "is damaged: it has 3 bytes, expected 2") as error:
            self.install(lambda _url, path: Path(path).write_bytes(b"bad"))
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.model_damaged")

    def test_a_missing_file_names_the_command(self):
        with self.assertRaisesRegex(DependencyError, "Run scripts/prepare_higgs_model.py") as error:
            files.verify_model_files(self.directory, self.files)
        self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.model_missing")

    def test_the_command_starts_the_server_one_time(self):
        for options, starts in (([], 1), (["--download-only"], 0)):
            with (
                self.subTest(options=options),
                patch.object(sys, "argv", ["prepare", *options]),
                patch.object(prepare_higgs_model, "install_model") as install,
                patch.object(prepare_higgs_model, "start_server") as start,
            ):
                prepare_higgs_model.main()
                install.assert_called_once()
                self.assertEqual((start.call_count, start.return_value.close.call_count), (starts, starts))

    def test_a_start_verifies_the_files_and_prepares_the_environment(self):
        executable = self.root / "venv" / "bin" / "sgl-omni"
        cache = self.root / "cache"
        with patch.object(backend, "model_files", return_value=self.files):
            with self.assertRaisesRegex(DependencyError, "model file is missing"):
                backend.start_server(executable, self.directory, cache, "1GiB")
            self.install(self.download)
            with self.assertRaisesRegex(DependencyError, "no CUDA tools") as error:
                backend.start_server(executable, self.directory, cache, "1GiB")
            self.assertEqual(error.exception.code, "dictator.synthesis.higgs_tts3.server_missing")
            cuda = self.root / "venv" / "lib" / "python3.12" / "site-packages" / "nvidia" / "cu13"
            cuda.mkdir(parents=True)
            with patch.object(backend, "HiggsServer") as start:
                backend.start_server(executable, self.directory, cache, "1GiB")
        command, environment = start.call_args.args
        self.assertEqual(command[:2], [str(executable), "serve"])
        self.assertEqual(command[command.index("--tts_engine.engine.kv_cache_bytes") + 1], "1GiB")
        self.assertEqual((environment["CUDA_HOME"], environment["HOME"]), (str(cuda), str(cache)))
        self.assertTrue(environment["PATH"].startswith(f"{executable.parent}:{cuda / 'bin'}:"))
        self.assertTrue(cache.is_dir())
        self.assertIn(server.MODEL_NAME, command)


class RequestValidationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = LocalArtifactStore(Path(temporary.name))
        self.speaker = self.store.write_artifact([b"wav"], filename="speaker.wav", media_type="audio/wav")

    def prepare(self, **changes):
        options = dict(
            speaker_artifact_id=self.speaker.artifact_id,
            text="Good evening.",
            text_artifact_id="",
            language_code="en",
            max_duration_seconds=0.0,
            include_timeline=False,
            engine=SynthesisEngine.HIGGS_TTS3,
            speaker_transcript_text="Words of the speaker.",
        )
        return workflow.prepare_synthesis_request(self.store, **{**options, **changes})

    def test_a_valid_request_has_its_base_language_and_speaker(self):
        prepared = self.prepare(language_code="pt-BR", max_duration_seconds=2.5)
        self.assertEqual(prepared.synthesis_request.language_code, "pt")
        self.assertEqual(prepared.synthesis_request.cap_seconds, 2.5)
        self.assertEqual(prepared.synthesis_request.speaker_wav, self.speaker.path)
        self.assertEqual(prepared.audio_format.sample_rate_hz, 24_000)
        self.assertEqual(self.prepare(language_code="").synthesis_request.language_code, "en")

    def test_each_invalid_input_has_its_code(self):
        higgs = "dictator.synthesis.higgs_tts3"
        control_token = "Hello <|emotion:anger|>"
        control_artifact = self.store.write_artifact([control_token.encode()], filename="text.txt", media_type="text/plain")
        for changes, code in (
            ({"speaker_artifact_id": ""}, "dictator.grpc.voice.speaker_artifact_required"),
            ({"speaker_transcript_text": None}, f"{higgs}.reference_text_required"),
            ({"speaker_transcript_text": " \n"}, f"{higgs}.reference_text_required"),
            ({"speaker_transcript_text": control_token}, f"{higgs}.control_token_unsupported"),
            ({"text": control_token}, f"{higgs}.control_token_unsupported"),
            ({"text_artifact_id": control_artifact.artifact_id}, f"{higgs}.control_token_unsupported"),
            ({"preset_speaker": "narrator"}, f"{higgs}.speaker_unsupported"),
            ({"language_code": "tlh"}, f"{higgs}.language_unsupported"),
            ({"text_format": SynthesisTextFormat.SSML}, f"{higgs}.ssml_unsupported"),
            ({"text": "<speak>Hello</speak>"}, f"{higgs}.ssml_unsupported"),
            ({"text": "  "}, "dictator.grpc.voice.missing_text"),
            ({"text": "... !"}, "dictator.grpc.voice.missing_text"),
            ({"max_duration_seconds": float("nan")}, "dictator.synthesis.duration_invalid"),
            ({"max_duration_seconds": -1.0}, "dictator.synthesis.duration_invalid"),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError) as error:
                self.prepare(**changes)
            self.assertEqual(error.exception.code, code)


if __name__ == "__main__":
    unittest.main()
