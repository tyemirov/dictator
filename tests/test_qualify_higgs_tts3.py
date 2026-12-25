"""Tests for the I001 qualification script. They use no GPU and no model."""

from __future__ import annotations

import base64
import contextlib
import http.server
import io
import json
from pathlib import Path
import runpy
import signal
import sys
import tempfile
import threading
import unittest
from unittest import mock

from scripts import qualify_higgs_tts3 as qualify


def tone(seconds: float, level: int = 8000) -> bytes:
    pair = level.to_bytes(2, "little", signed=True) + (-level).to_bytes(2, "little", signed=True)
    return pair * int(seconds * qualify.SAMPLE_RATE_HZ / 2)


class TextTests(unittest.TestCase):
    def test_pack_sentences_keeps_all_text_and_the_limit(self) -> None:
        text = "One is here. Two is here. Three is here."
        chunks = qualify.pack_sentences(text, 26)
        self.assertEqual(" ".join(chunks), text)
        self.assertEqual(chunks, ("One is here. Two is here.", "Three is here."))

    def test_comparison_passages_cover_each_language(self) -> None:
        passages = {passage.name: passage for passage in qualify.comparison_passages(400)}
        self.assertEqual(len(passages), 9)
        self.assertEqual(passages["bg-short"].reference_language, "en")
        for name, passage in passages.items():
            self.assertTrue(passage.text)
            if name.endswith("-long"):
                self.assertGreater(len(passage.chunks), 1)
                self.assertLessEqual(max(map(len, passage.chunks)), 400)

    def test_word_error_rate(self) -> None:
        self.assertEqual(qualify.word_error_rate("Кто-то ещё там.", "кто то еще там"), 0)
        self.assertEqual(qualify.word_error_rate("за́мок", "замок"), 0)
        self.assertEqual(qualify.word_error_rate("one two three four", "one too three"), 0.5)
        self.assertEqual(qualify.word_error_rate("one", "one and two"), 2)


class AudioTests(unittest.TestCase):
    def test_wav_seconds_rejects_a_different_format(self) -> None:
        content = qualify.encode_wav(tone(1.5))
        self.assertEqual(qualify.wav_seconds(content), 1.5)
        with mock.patch.object(qualify, "SAMPLE_RATE_HZ", 16_000):
            other = qualify.encode_wav(tone(1))
        with self.assertRaisesRegex(ValueError, "unexpected WAV format"):
            qualify.wav_seconds(other)

    def test_join_wavs_adds_a_pause(self) -> None:
        joined = qualify.join_wavs([qualify.encode_wav(tone(1)), qualify.encode_wav(tone(1))], pause_seconds=0.5)
        self.assertEqual(qualify.wav_seconds(joined), 2.5)
        self.assertEqual(qualify.longest_silence_seconds(joined), 0.5)

    def test_speech_defect_finds_silence_and_the_token_limit(self) -> None:
        text = "x" * 100
        self.assertEqual(qualify.token_limit(text), 400)
        self.assertEqual(qualify.token_limit("Hi."), qualify.MINIMUM_TOKEN_LIMIT)
        self.assertIsNone(qualify.speech_defect(text, qualify.encode_wav(tone(6))))
        stuck = qualify.encode_wav(tone(2) + bytes(3 * 48_000) + tone(1))
        self.assertEqual(qualify.speech_defect(text, stuck), "3.0 s of silence")
        self.assertEqual(qualify.speech_defect(text, qualify.encode_wav(tone(16))), "token limit")


class MemoryTests(unittest.TestCase):
    def test_used_gpu_memory_reads_nvidia_smi(self) -> None:
        with mock.patch.object(qualify.subprocess, "check_output", return_value="1887\n"):
            self.assertEqual(qualify.used_gpu_memory_mib(), 1887)

    def test_peak_memory_keeps_the_highest_value(self) -> None:
        values, done = iter([10, 30]), threading.Event()

        def read() -> int:
            value = next(values, None)
            if value is None:
                done.set()
            return value or 20

        with qualify.PeakMemory(read, interval_seconds=0) as peak:
            self.assertTrue(done.wait(5))
        self.assertEqual(peak.mib, 30)

    def test_wait_for_memory(self) -> None:
        with mock.patch.object(qualify.time, "sleep"):
            self.assertIsNotNone(qualify.wait_for_memory(10, 5, iter([30, 10]).__next__))
        self.assertIsNone(qualify.wait_for_memory(10, -1, lambda: 30))

    def test_require_free_memory_protects_other_services(self) -> None:
        self.assertEqual(qualify.require_free_memory(100, lambda: 100), 100)
        with self.assertRaisesRegex(SystemExit, "101 MiB in use"):
            qualify.require_free_memory(100, lambda: 101)


class SpeechHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._reply(200, b"{}")

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._reply(400 if body["input"] == "bad" else 200, body["input"].encode())

    def _reply(self, status: int, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *arguments) -> None:
        pass


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def start(self, code: str, port: int = 1) -> qualify.HiggsServer:
        command = [sys.executable, "-c", code]
        server = qualify.HiggsServer(command, port, self.directory / "server.log", {})
        self.addCleanup(server.stop)
        return server

    def test_requests(self) -> None:
        fake = http.server.ThreadingHTTPServer((qualify.HOST, 0), SpeechHandler)
        self.addCleanup(fake.server_close)
        self.addCleanup(fake.shutdown)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        server = self.start("import time; time.sleep(60)", fake.server_port)
        self.assertGreaterEqual(server.wait_until_ready(5), 0)
        self.assertEqual(server.speak({"input": "hello"}), b"hello")
        with self.assertRaisesRegex(RuntimeError, "HTTP 400: b'bad'"):
            server.speak({"input": "bad"})
        server.cancel_after({"input": "hello"}, 0)
        self.assertEqual(server.stop(), "SIGTERM")
        self.assertEqual(server.process.returncode, -signal.SIGTERM)
        self.assertEqual(server.stop(), "none")

    def test_a_server_that_stops_or_does_not_start(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "stopped with code 3"):
            self.start("raise SystemExit(3)").wait_until_ready(10)
        with mock.patch.object(qualify.time, "sleep"), self.assertRaisesRegex(TimeoutError, "not ready"):
            self.start("import time; time.sleep(60)").wait_until_ready(0.05)

    def test_stop_kills_a_server_that_ignores_the_first_signal(self) -> None:
        code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('on', flush=True); time.sleep(60)"
        server = self.start(code)
        while "on" not in (self.directory / "server.log").read_text():
            self.assertIsNone(server.process.poll())
        self.assertEqual(server.stop(timeout_seconds=0.2), "SIGKILL")

    def test_server_environment_adds_the_cuda_tools(self) -> None:
        cuda_home = self.directory / "lib" / "python3.11" / "site-packages" / "nvidia" / "cu13"
        cuda_home.mkdir(parents=True)
        environment = qualify.server_environment(self.directory / "bin" / "sgl-omni", {"PATH": "/usr/bin"})
        self.assertEqual(environment["CUDA_HOME"], str(cuda_home))
        self.assertEqual(environment["PATH"], f"{self.directory / 'bin'}:{cuda_home / 'bin'}:/usr/bin")

    def test_speech_request_contains_the_reference(self) -> None:
        body = qualify.speech_request("Hello there.", b"wav", "The reference.", 7)
        self.assertEqual(base64.b64decode(body["ref_audio"].split(",")[1]), b"wav")
        self.assertEqual((body["ref_text"], body["seed"]), ("The reference.", 7))
        self.assertEqual(body["max_new_tokens"], qualify.MINIMUM_TOKEN_LIMIT)


class StepTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name)
        save = qualify.audio_writer(self.output, "reference")
        for language in ("en", "fr", "es", "ru"):
            save(language, qualify.encode_wav(tone(1)))
        for target, value in (("used_gpu_memory_mib", 100), ("require_free_memory", 100), ("wait_for_memory", 0.0)):
            patcher = mock.patch.object(qualify, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_step(self, step: str, *options: str) -> dict[str, object]:
        with mock.patch.object(sys, "argv", ["qualify", step, "--output", str(self.output), *options]):
            qualify.main()
        return json.loads((self.output / f"{step}.json").read_text())

    def test_measure_passages(self) -> None:
        saved = {}
        passage = qualify.Passage("en-long", "en", "en", ("One.", "Two."))
        results = qualify.measure_passages([passage], lambda *_: qualify.encode_wav(tone(1)), saved.__setitem__)
        self.assertEqual((results[0]["chunks"], results[0]["audio_seconds"]), (2, 2.0))
        self.assertEqual(qualify.wav_seconds(saved["en-long"]), 2.35)

    def higgs(self, speak) -> mock.Mock:
        server = mock.Mock(speak=speak)
        server.wait_until_ready.return_value = 90.0
        server.stop.return_value = "SIGTERM"
        for target, value in (("HiggsServer", server), ("server_environment", {})):
            patcher = mock.patch.object(qualify, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return server

    def test_higgs_repeats_a_chunk_that_has_a_defect(self) -> None:
        good, stuck = qualify.encode_wav(tone(2)), qualify.encode_wav(tone(1) + bytes(3 * 48_000))
        replies = iter([stuck])
        server = self.higgs(lambda body: next(replies, good))
        results = self.run_step("higgs", "--soak", "2")
        self.assertEqual([entry["defect"] for entry in results["rejected"]], ["3.0 s of silence"])
        self.assertEqual(len(results["passages"]), 9)
        self.assertEqual(len(results["length_probe"]), len(qualify.LENGTH_PROBE_CHARACTERS))
        self.assertEqual(results["soak"]["failures"], [])
        server.cancel_after.assert_called_once()
        server.stop.assert_called_once()

    def test_higgs_records_soak_failures(self) -> None:
        good, stuck = qualify.encode_wav(tone(2)), qualify.encode_wav(tone(1) + bytes(3 * 48_000))
        soak = iter([stuck, RuntimeError("HTTP 500")])
        server = self.higgs(lambda body: good)

        def speak(body):
            reply = next(soak) if server.cancel_after.called and body["seed"] != qualify.SEED else good
            if isinstance(reply, Exception):
                raise reply
            return reply

        server.speak = speak
        failures = self.run_step("higgs", "--soak", "2")["soak"]["failures"]
        self.assertRegex(failures[0], r"^0: 3.0 s of silence for \d+ characters$")
        self.assertEqual(failures[1], "1: HTTP 500")

    def test_higgs_stops_the_server_after_a_failure(self) -> None:
        server = self.higgs(lambda body: qualify.encode_wav(tone(1) + bytes(3 * 48_000)))
        with self.assertRaisesRegex(RuntimeError, "4 seeds gave a defect"):
            self.run_step("higgs")
        server.stop.assert_called_once()
        results = json.loads((self.output / "higgs.json").read_text())
        self.assertEqual((len(results["rejected"]), results["stop_signal"]), (4, "SIGTERM"))

    def test_reference_writes_one_clip_for_each_language(self) -> None:
        import numpy as np

        with mock.patch("dictator.synthesis.pocket.backend.PocketTTSBackend") as backend:
            backend.return_value.speak.return_value = np.full(24_000, 0.5, dtype=np.float32)
            with mock.patch.object(sys, "argv", ["qualify", "reference", "--output", str(self.output)]):
                qualify.main()
        self.assertEqual(backend.return_value.speak.call_count, 4)
        self.assertEqual(qualify.wav_seconds((self.output / "reference" / "ru.wav").read_bytes()), 1.0)

    def test_score_reads_the_audio_of_both_engines(self) -> None:
        probes = [{"text": "One two."}] * len(qualify.LENGTH_PROBE_CHARACTERS)
        qualify.write_results(self.output, "higgs", {"length_probe": probes})
        qualify.audio_writer(self.output, "higgs")("probe-100-0", b"")
        qualify.audio_writer(self.output, "qwen3")("en-short", b"")
        whisper = mock.Mock()
        whisper.load_model.return_value.transcribe.return_value = {"text": " One."}
        with mock.patch.dict(sys.modules, {"whisper": whisper}):
            with mock.patch.object(sys, "argv", ["qualify", "score", "--output", str(self.output)]):
                qualify.main()
        scores = json.loads((self.output / "scores.json").read_text())["scores"]
        self.assertEqual([(score["engine"], score["passage"]) for score in scores],
                         [("higgs", "probe-100-0"), ("qwen3", "en-short")])  # fmt: skip
        self.assertEqual(scores[0]["word_error_rate"], 0.5)


class CommandTests(unittest.TestCase):
    def test_the_script_runs_directly(self) -> None:
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["qualify", "--help"]), contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(qualify.__file__, run_name="__main__")
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn("--server-option", output.getvalue())


if __name__ == "__main__":
    unittest.main()
