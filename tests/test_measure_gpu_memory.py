"""Tests for the GPU memory measurement command without a GPU."""

from __future__ import annotations

from argparse import Namespace
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import types
import unittest
from unittest.mock import MagicMock, patch

from dictator.alignment import whisperx_backend
from dictator.runtime.gpu_memory import MODEL_NAMES, GpuMemory
from dictator.synthesis import service
from dictator.synthesis.models import SynthesisEngine
from scripts import measure_gpu_memory

from pocket_tts_fakes import FakePocketBackend


class FakeProcess:
    """Runs its target in this process and stays alive for a fixed number of checks."""

    def __init__(self, target, args=(), exitcode=0, checks=3):
        self.target, self.args, self.exitcode, self.checks = target, args, exitcode, checks

    def start(self):
        if self.exitcode == 0:
            self.target(*self.args)

    def join(self):
        pass

    def is_alive(self):
        self.checks -= 1
        return self.checks >= 0


class FakeQueue(list):
    put = list.append
    get = list.pop


class MeasureGpuMemoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ("speech.txt", "speaker.txt"):
            (self.root / name).write_text("Good evening. Good night.", encoding="utf-8")
        self.arguments = Namespace(
            audio=self.root / "speech.wav",
            transcript=self.root / "speech.txt",
            speaker=self.root / "speaker.wav",
            speaker_transcript=self.root / "speaker.txt",
            language="en",
        )

    def context(self, exitcode=0):
        return SimpleNamespace(
            SimpleQueue=FakeQueue, Process=lambda target, args=(): FakeProcess(target, args, exitcode=exitcode)
        )

    def test_each_model_of_the_memory_table_has_a_use(self):
        self.assertEqual(set(measure_gpu_memory.model_uses(self.arguments)), set(MODEL_NAMES))

    def test_the_result_is_the_memory_that_torch_reserved(self):
        torch = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True, max_memory_reserved=lambda: 7 * 2**20)
        )
        use = MagicMock(__name__="use")
        with (
            patch.dict(sys.modules, {"torch": torch}),
            patch.object(measure_gpu_memory.multiprocessing, "get_context", return_value=self.context()),
        ):
            self.assertEqual(measure_gpu_memory.measure(use, "argument"), 7)
        use.assert_called_once_with("argument")

    def test_a_measurement_without_a_gpu_stops(self):
        torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))
        use, results = MagicMock(), FakeQueue()
        with patch.dict(sys.modules, {"torch": torch}), self.assertRaisesRegex(SystemExit, "GPU is not available"):
            measure_gpu_memory.report_reserved_memory(results, use)
        use.assert_not_called()
        self.assertEqual(results, [])

    def test_the_result_of_a_model_process_is_the_largest_decrease(self):
        readings = [GpuMemory(free, 24_000) for free in (20_000, 9_000, 6_000, 12_000)]
        with (
            patch.object(measure_gpu_memory, "read_gpu_memory", side_effect=readings),
            patch.object(measure_gpu_memory, "SAMPLE_SECONDS", 0),
            patch.object(measure_gpu_memory.multiprocessing, "get_context", return_value=self.context()),
        ):
            self.assertEqual(measure_gpu_memory.measure_processes(MagicMock()), 14_000)

    def test_a_failed_use_stops_the_command(self):
        with patch.object(measure_gpu_memory.multiprocessing, "get_context", return_value=self.context(exitcode=1)):
            with self.assertRaisesRegex(SystemExit, "use_silero stopped with code 1"):
                measure_gpu_memory.measure(measure_gpu_memory.use_silero, self.arguments)

    def test_each_synthesis_engine_speaks_and_stops(self):
        engines = {engine: MagicMock() for engine in (SynthesisEngine.HIGGS_TTS3, SynthesisEngine.SILERO_RU)}
        for engine in engines.values():
            engine.open_session.return_value.build_chunks.return_value = (service.SynthesisChunk.from_text("One."),)
        pools = []

        def build(_config, coordinator):
            pools.append(FakePocketBackend(gpu_memory=coordinator))
            return {**engines, SynthesisEngine.POCKET_TTS: pools[-1]}

        with patch.object(service, "build_synthesis_backends", build):
            for use in (measure_gpu_memory.use_higgs, measure_gpu_memory.use_silero, measure_gpu_memory.use_pocket_tts):
                use(self.arguments)
        request = engines[SynthesisEngine.HIGGS_TTS3].open_session.call_args.args[0]
        self.assertEqual((request.speaker_wav, request.language_code), (self.arguments.speaker, "en"))
        self.assertEqual(request.speaker_transcript_text, "Good evening. Good night.")
        for engine in engines.values():
            engine.open_session.return_value.synthesise_chunk.assert_called_once_with("One.")
            engine.open_session.return_value.close.assert_called_once()
        self.assertTrue(pools[-1].workers[0].closed)

    def test_the_other_models_do_one_request(self):
        transcription = types.ModuleType("dictator.transcription.service")
        transcription.load_whisper_model, transcription.transcribe = MagicMock(), MagicMock()
        extraction = types.ModuleType("dictator.extraction.service")
        extraction.load_diarization_pipeline = MagicMock()
        fakes = {"dictator.transcription.service": transcription, "dictator.extraction.service": extraction}
        with (
            patch.dict(sys.modules, fakes),
        ):
            measure_gpu_memory.use_whisper(self.arguments, "base")
            measure_gpu_memory.use_pyannote(self.arguments)
        transcription.load_whisper_model.assert_called_once_with("base")
        transcription.transcribe.assert_called_once()
        extraction.load_diarization_pipeline.return_value.assert_called_once_with(str(self.arguments.audio))

    def test_an_alignment_model_processes_the_complete_audio(self):
        audio_module = SimpleNamespace(load_audio=lambda path: f"audio of {path}")
        for model_type in ("torchaudio", "huggingface"):
            torch, model = MagicMock(), MagicMock()
            with (
                self.subTest(model_type=model_type),
                patch.dict(sys.modules, {"torch": torch}),
                patch.object(whisperx_backend, "load_whisperx_alignment_modules", return_value=("module", audio_module)),
                patch.object(
                    whisperx_backend, "load_alignment_model", return_value=(model, {"type": model_type})
                ) as load,
            ):
                measure_gpu_memory.use_whisperx(self.arguments, "ru")
                load.assert_called_once_with("ru", "cuda", "module")
                torch.from_numpy.assert_called_once_with(f"audio of {self.arguments.audio}")
                output = model.return_value
                expected = output.__getitem__.return_value if model_type == "torchaudio" else output.logits
                torch.log_softmax.assert_called_once_with(expected, dim=-1)

    def test_the_alignment_languages_have_the_size_that_they_measure(self):
        for size, language in measure_gpu_memory.WHISPERX_LANGUAGES.items():
            self.assertEqual(whisperx_backend.whisperx_model_name(language), f"whisperx/{size}")

    def test_the_command_writes_one_line_for_each_model(self):
        options = ["--audio", "a.wav", "--transcript", "a.txt", "--speaker", "s.wav", "--speaker-transcript", "s.txt"]
        models = ["--model", "higgs_tts3", "--model", "whisper/base"]
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["measure", *options, *models]),
            patch.object(measure_gpu_memory, "measure", return_value=1),
            patch.object(measure_gpu_memory, "measure_processes", return_value=2),
            contextlib.redirect_stdout(output),
        ):
            measure_gpu_memory.main()
        self.assertEqual(
            [json.loads(line) for line in output.getvalue().splitlines()],
            [{"model": "higgs_tts3", "mib": 2}, {"model": "whisper/base", "mib": 1}],
        )


if __name__ == "__main__":
    unittest.main()
