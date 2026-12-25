import contextlib
import gzip
import inspect
import json
import os
from pathlib import Path
import resource
import signal
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import MagicMock, call, patch
import wave

import numpy as np

from dictator.runtime import CanceledError, DependencyError, ProcessingError, SpeechExecutionRuntime, ValidationError
from dictator.runtime.jobs import LocalSynthesisJobStore, SynthesisJobManager, SynthesisJobState
from dictator.storage import LocalArtifactStore
from dictator.synthesis import SynthesisConfig
from dictator.synthesis.models import SynthesisEngine, SynthesisTextFormat
from dictator.synthesis.pocket import LANGUAGES, SAMPLE_RATE_HZ, backend, worker
from dictator.synthesis.pocket.stress import RussianStress, StressDictionary, load_ruaccent
from dictator.synthesis.pocket.text import SEEDS, narrative_chunks
from dictator.synthesis.service import SpeechSynthesisService
from dictator.synthesis.stop import never_stop
from dictator.synthesis.text import looks_like_ssml
from dictator.synthesis.workflow import execute_synthesis_request, prepare_synthesis_request
from scripts import prefetch_synthesis_models as prefetch

from pocket_tts_fakes import PASSAGES, FakePocketBackend, FakeWorker, coordinator_without_gpu, use_real_packages

VOICES = Path(backend.__file__).with_name("voices")


def wav_info(path):
    with wave.open(str(path)) as audio:
        return audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getnframes()


class PocketTextTests(unittest.TestCase):
    def test_the_blue_door_gives_the_utterances_of_the_f041_trials(self):
        for language in LANGUAGES:
            with self.subTest(language=language):
                chunks = narrative_chunks(language, "\n\n".join(PASSAGES[language]["paragraphs"]))
                self.assertEqual([chunk.text for chunk in chunks], PASSAGES[language]["utterances"])
                self.assertEqual(
                    " ".join(chunk.timeline_text for chunk in chunks), " ".join(PASSAGES[language]["paragraphs"])
                )

    def test_only_a_blank_line_ends_a_paragraph(self):
        chunks = narrative_chunks("en", "A wrapped\r\nline.\n \nThe next one.\n\n* * *\n\nLast\x00 one")
        self.assertEqual([chunk.text for chunk in chunks], ["A wrapped line.", "The next one.", "Last one."])

    def test_the_ellipsis_decimal_and_titles_stay(self):
        text = "Mila said, “12.5 euros.” Then she left… She met Mr. Brown and J. Martin there."
        prompt = " ".join(chunk.text for chunk in narrative_chunks("en", text))
        for expected in ("12.5", "left…", "Mr. Brown", "J. Martin"):
            self.assertIn(expected, prompt)
        self.assertNotIn("...", prompt)
        self.assertNotIn("…", " ".join(chunk.text for chunk in narrative_chunks("es", "Ana… espera. No vino.")))

    def test_chunks_are_bounded_and_keep_every_word(self):
        words = " ".join(f"word{index}," for index in range(400)) + " " + "A" * 250
        chunks = narrative_chunks("en", words)
        self.assertLessEqual(max(len(chunk.timeline_text) for chunk in chunks), 145)
        self.assertEqual("".join(chunk.timeline_text for chunk in chunks).replace(" ", ""), words.replace(" ", ""))

    def test_a_long_russian_sentence_stops_after_a_clause(self):
        paragraph = (
            "Она смотрела на строчку, которую только что прочла, а Фёдор подвинул записку поближе к ней,"
            " оставив её в светлом кругу между двумя старыми лампами."
        )
        chunks = narrative_chunks("ru", paragraph)
        self.assertEqual(
            [chunk.text for chunk in chunks],
            [
                "Она смотрела на строчку, которую только что прочла, а Фёдор подвинул записку поближе к ней,",
                "оставив её в светлом кругу между двумя старыми лампами.",
            ],
        )
        self.assertEqual(" ".join(chunk.timeline_text for chunk in chunks), paragraph)

    def test_a_long_russian_sentence_keeps_an_initial_with_the_name(self):
        chunks = narrative_chunks(
            "ru",
            "Вечером в большом старом доме на берегу реки собрались все гости, и хозяин прочитал им стихи,"
            " которые когда-то написал А. Пушкин для своих друзей и соседей.",
        )
        self.assertEqual(
            [chunk.text for chunk in chunks],
            [
                "Вечером в большом старом доме на берегу реки собрались все гости, и хозяин прочитал им стихи,",
                "которые когда-то написал А. Пушкин для своих друзей и соседей.",
            ],
        )

    def test_a_long_russian_text_without_clauses_is_bounded(self):
        for text in ("Да, " + "слово " * 80, "а" * 130 + " " + "б" * 130 + ", " + "в" * 130):
            with self.subTest(text=text[:10]):
                chunks = narrative_chunks("ru", text)
                self.assertLessEqual(max(len(chunk.timeline_text) for chunk in chunks), 145)
                self.assertEqual(" ".join(chunk.timeline_text for chunk in chunks).replace(" ", ""), text.replace(" ", ""))
                self.assertTrue(all(chunk.text[-1] in ".," for chunk in chunks))


class RussianStressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dictionary = StressDictionary(worker.VoiceFile("ru", VOICES / "ru.bin").stress)

    def mark(self, text, accentuated):
        return RussianStress(self.dictionary, lambda _: accentuated).mark(text)

    def test_the_dictionary_marks_a_word_with_one_possible_stress(self):
        self.assertEqual(self.mark("Она подняла огоньков.", "Он+а п+одняла +огоньков."), "Она́ подняла́ огонько́в.")
        self.assertEqual(RussianStress(StressDictionary([]), str).mark("слово"), "слово")

    def test_the_sentence_selects_the_stress_of_homographs_and_unknown_words(self):
        self.assertEqual(self.mark("В полуночи, на краю леса", "В пол+уночи, на кра+ю л+еса"), "В полу́ночи, на краю́ ле́са")
        self.assertEqual(self.mark("щу" * 40, "щ+у" + "щу" * 39), "щу\u0301" + "щу" * 39)

    def test_the_sentence_selects_the_stress_of_a_compound(self):
        self.assertEqual(self.mark("диван-кровать", "див+ан-кров+ать"), "дива́н-крова́ть")
        self.assertEqual(self.mark("чудо-дерево", "чудо-дерево"), "чу́до-де́рево")

    def test_the_author_selects_the_stress_of_only_one_part_of_a_compound(self):
        for word, accentuated, expected in (
            ("тёмно-синее", "т+ёмно-с+инее", "тёмно-си́нее"),
            ("Ми́ла-красавица", "м+ила-крас+авица", "Ми́ла-краса́вица"),
            ("диван-крова́ть", "див+ан-кр+овать", "дива́н-крова́ть"),
            # RuAccent selects no stress in the other part, so the dictionary selects it.
            ("жёлто-синий", "ж+ёлто-синий", "жёлто-си́ний"),
            ("всё-таки", "вс+ё-таки", "всё-таки"),
            ("чьё-либо", "чь+ё-либ+о", "чьё-либо"),
            ("кто́-нибудь", "кт+о-ниб+удь", "кто́-нибудь"),
        ):
            with self.subTest(word=word):
                self.assertEqual(self.mark(word, accentuated), expected)

    def test_the_stress_is_before_a_particle(self):
        for word, expected in (
            ("чем-нибудь", "че́м-нибудь"), ("Что-то", "Что́-то"), ("кому-либо", "кому́-либо"), ("давно-то", "давно́-то"),
        ):  # fmt: skip
            with self.subTest(word=word):
                self.assertEqual(self.mark(word, "ком+у-либ+о" if word == "кому-либо" else word), expected)

    def test_the_prefix_of_an_indefinite_word_has_no_stress(self):
        for word, accentuated, expected in (
            ("Кое-где", "К+ое-где", "Кое-где́"),
            ("кое-куда", "к+ое-куд+а", "кое-куда́"),
            ("кое-чём", "к+ое-чём", "кое-чём"),
            ("ко́е-где", "к+ое-где", "ко́е-где"),
        ):
            with self.subTest(word=word):
                self.assertEqual(self.mark(word, accentuated), expected)

    def test_a_possessive_adverb_has_its_own_stress(self):
        for word, accentuated, expected in (
            ("По-моему", "По-моем+у", "По-мо́ему"),
            ("по-твоему", "по-твоем+у", "по-тво́ему"),
            ("по-своему", "по-своем+у", "по-сво́ему"),
            ("по-моему-то", "по-моем+у-то", "по-мо́ему-то"),
            ("по-моему́", "по-моем+у", "по-моему́"),
            ("по моему", "по моем+у", "по моему́"),
        ):
            with self.subTest(word=word):
                self.assertEqual(self.mark(word, accentuated), expected)

    def test_the_accents_and_letters_of_the_author_stay(self):
        self.assertEqual(self.mark("Ми́ла пришёл в дом.", "Мил+а пришл+о в д+ом."), "Ми́ла пришёл в дом.")
        self.assertEqual(self.mark("небо", "н+ёбо"), "не́бо")

    def test_ruaccent_gets_the_text_without_the_accents_of_the_author(self):
        received = []

        def accentuate(text):
            received.append(text)
            return "«Г+олову... 12 № Zoo — под+умал»"

        marked = RussianStress(self.dictionary, accentuate).mark("«Го́лову… 12 № Zoo — подумал»")
        self.assertEqual(received, ["«Голову... 12 № Zoo — подумал»"])
        self.assertEqual(marked, "«Го́лову… 12 № Zoo — поду́мал»")

    def test_another_sequence_of_letters_is_an_error(self):
        with self.assertRaises(ValueError):
            self.mark("слово и дело", "сл+ово")

    def test_ruaccent_loads_only_the_files_of_the_catalog(self):
        import ruaccent

        dictionaries = {
            "omographs": {"потом": ["п+отом", "пот+ом"]}, "yo_words": {}, "yo_homographs": {},
            "accents_nn": {"слово": "сл+ово", "северо": "сев+еро", "запад": "з+апад"},
        }  # fmt: skip
        catalog = json.loads(backend.CATALOG_PATH.read_text(encoding="utf-8"))["ru"]
        with tempfile.TemporaryDirectory() as temporary, contextlib.ExitStack() as patches:
            root = Path(temporary) / "stress"
            for name in catalog:
                if name.startswith("stress/"):
                    path = Path(temporary) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
            for name, content in dictionaries.items():
                with gzip.open(root / "dictionary" / f"{name}.json.gz", "wt", encoding="utf-8") as output:
                    json.dump(content, output)
            package = ruaccent.ruaccent
            loaded = []
            for network in ("OmographModel", "AccentModel", "YoHomographModel", "StressUsagePredictorModel"):
                patches.enter_context(
                    patch.object(getattr(package, network), "load", lambda _, path, device: loaded.append(Path(path)))
                )
            download = patches.enter_context(patch.object(package, "snapshot_download"))
            for network, prediction in (("YoHomographModel", "predict_yo_homographs"), ("StressUsagePredictorModel", "predict_stress_usage")):
                patches.enter_context(patch.object(getattr(package, network), prediction, return_value=[]))
            classify = patches.enter_context(patch.object(package.OmographModel, "classify", return_value=["пот+ом"]))
            accentuate = load_ruaccent(root)
            self.assertEqual(accentuate("Потом слово"), "Пот+ом сл+ово")
            self.assertEqual(classify.call_args.args[1], ["п+отом", "пот+ом"])
            self.assertEqual(accentuate("северо-запад"), "с+еверо-з+апад")
            download.assert_not_called()
            for path in loaded:
                self.assertIn(f"stress/{path.relative_to(root)}/model.onnx", catalog)
            self.assertEqual(len(loaded), 4)


class PocketWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)

    def test_every_bundled_voice_matches_the_catalog(self):
        catalog = json.loads(backend.CATALOG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(tuple(catalog), LANGUAGES)
        for language in LANGUAGES:
            with self.subTest(language=language), tempfile.TemporaryDirectory() as directory:
                pinned = catalog[language]["voice.bin"]
                source = VOICES.parent / pinned["bundled"]
                self.assertEqual(source.stat().st_size, pinned["bytes"])
                (Path(directory) / "voice.bin").write_bytes(source.read_bytes())
                with patch.object(backend.json, "loads", return_value={language: {"voice.bin": pinned}}):
                    backend.verify_files(language, Path(directory))
                voice = worker.VoiceFile(language, source)
                state = voice.model_state("cpu")
                self.assertEqual(state["transformer.layers.5.self_attn"]["cache"].shape, (2, 1, voice.frames, 16, 64))
                self.assertEqual(voice.stress is not None, language == "ru")

    def test_a_damaged_voice_is_rejected(self):
        data = (VOICES / "en.bin").read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "voice.bin"
            for content, error in ((data + b"\0", "unexpected data"), (data[:-9], ""), (data, "not a voice file for fr")):
                path.write_bytes(content)
                with self.subTest(error=error), self.assertRaisesRegex((ValueError, struct.error), error):
                    worker.VoiceFile("fr" if content is data else "en", path)

    def test_the_narrator_loads_local_files_and_speaks_the_exact_text(self):
        import torch

        for language, seed, decode_steps in (("en", 626, 1), ("ru", 1, 8)):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "config").mkdir()
                config = json.dumps(
                    {"weights_path": "hf://a", "weights_path_without_voice_cloning": "hf://b",
                     "flow_lm": {"lookup_table": {"tokenizer_path": "hf://c"}}}
                )
                (root / "config" / "english.yaml").write_text(config)
                (root / "config.yaml").write_text(config)
                (root / "voice.bin").write_bytes((VOICES / f"{language}.bin").read_bytes())
                loaded, steps, moved = [], [], []

                def load_model(config, sampler_decode_steps):
                    steps.append(sampler_decode_steps)
                    loaded.append(Path(config).read_text(encoding="utf-8"))
                    return model

                model = MagicMock()
                model.flow_lm.ldim = 32
                model._generate_audio_stream_short_text.side_effect = lambda **_: iter((torch.rand(3), torch.rand(2)))
                package = types.SimpleNamespace(
                    __file__=str(root / "__init__.py"), TTSModel=types.SimpleNamespace(load_model=load_model)
                )
                with (
                    patch.dict(sys.modules, {"pocket_tts": package}),
                    patch.dict("os.environ", {}),
                    patch.object(torch, "set_num_threads") as threads,
                    patch.object(worker, "load_ruaccent", return_value=str) as load_stress,
                    patch.object(torch.Tensor, "to", lambda tensor, device: moved.append(device) or tensor),
                ):
                    narrator = worker.Narrator(language, root, "cuda:0")
                    self.assertEqual(os.environ["KPOCKET_TTS_ERROR_WITHOUT_EOS"], "1")
                threads.assert_called_once_with(1)
                self.assertEqual(load_stress.call_args_list, [call(root / "stress")] if language == "ru" else [])
                model.to.assert_called_once_with("cuda:0")
                self.assertEqual(set(moved), {"cuda:0"})
                self.assertEqual(steps, [decode_steps])
                self.assertNotIn("hf://", loaded[0])
                self.assertIn(str(root / "model.safetensors"), loaded[0])
                text = "огоньков и лес… видела она" if language == "ru" else "“Who's there?” she asked now."
                copied = []
                with patch.object(torch.Tensor, "cpu", lambda samples: copied.append(samples) or samples):
                    first = narrator.speak(text, seed)
                self.assertEqual(len(copied), 1)
                np.testing.assert_array_equal(first, narrator.speak(text, seed))
                # The selected takes start after one more latent of noise than the package draws.
                torch.manual_seed(seed)
                torch.randn(32)
                np.testing.assert_array_equal(first, torch.cat((torch.rand(3), torch.rand(2))).numpy())
                spoken = model._generate_audio_stream_short_text.call_args.kwargs
                self.assertEqual(spoken["frames_after_eos"], 3)
                self.assertIs(spoken["copy_state"], True)
                self.assertEqual(spoken["text_to_generate"].replace("\u0301", ""), text)
                self.assertEqual("\u0301" in spoken["text_to_generate"], language == "ru")
                narrator.speak("Два слова.", seed)
                self.assertEqual(model._generate_audio_stream_short_text.call_args.kwargs["frames_after_eos"], 5)

    def test_the_narrator_state_goes_to_the_device_of_the_model(self):
        import torch

        devices = []
        with patch.object(torch.Tensor, "to", lambda tensor, device: devices.append(device) or tensor):
            state = worker.VoiceFile("en", VOICES / "en.bin").model_state("cuda:0")
        self.assertEqual(devices, ["cuda:0"] * sum(len(layer) for layer in state.values()))

    def test_the_noise_comes_from_the_cpu_generator_for_each_device(self):
        import torch
        from pocket_tts.models.flow_lm import FlowLMModel

        with patch.object(torch.nn.init, "normal_", torch.nn.init.normal_):
            worker.draw_noise_on_the_cpu()
            on_the_gpu = MagicMock(shape=(1, 32), dtype=torch.float32)
            torch.manual_seed(626)
            torch.nn.init.normal_(on_the_gpu, mean=0.0, std=0.5)
            torch.manual_seed(626)
            np.testing.assert_array_equal(on_the_gpu.copy_.call_args.args[0].numpy(), (torch.randn(1, 32) * 0.5).numpy())

            # Model loading also uses this function, for parameters that have a gradient.
            self.assertTrue(torch.nn.Embedding(3, 2).weight.requires_grad)

            # The package draws the noise of each latent with this function.
            package = MagicMock(ldim=32, flow_type="lsd", bos_emb=torch.zeros(32))
            package.backbone.return_value = torch.zeros(1, 1, 8)
            package.flow_net.return_value = torch.zeros(1, 32)
            package.out_eos.return_value = torch.zeros(1, 1)
            with patch.object(torch.nn.init, "normal_", lambda noise, mean, std: noise.fill_(7.0)):
                latent, _ = FlowLMModel.forward(package, torch.zeros(1, 1, 32), None, {}, 1, 0.3, None, -4.0)
            self.assertEqual(latent.tolist(), [[7.0] * 32])

    def test_the_installed_package_has_the_method_that_the_narrator_uses(self):
        from pocket_tts import TTSModel

        self.assertEqual(
            list(inspect.signature(TTSModel._generate_audio_stream_short_text).parameters),
            ["self", "model_state", "text_to_generate", "frames_after_eos", "copy_state", "stop"],
        )

    def test_the_model_process_reports_load_and_speech_errors_without_the_text(self):
        previous = signal.getsignal(signal.SIGINT)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        import torch

        noise = patch.object(torch.nn.init, "normal_", torch.nn.init.normal_)
        noise.start()
        self.addCleanup(noise.stop)
        connection = MagicMock()
        with patch.object(worker, "Narrator", side_effect=OSError("no file")):
            worker.serve_language(connection, "en", "/models/en")
        connection.send.assert_called_once_with((worker.FAILED, "OSError: no file"))

        narrator = MagicMock()
        narrator.speak.side_effect = ["samples", RuntimeError("secret text")]
        connection = MagicMock()
        connection.recv.side_effect = [("One.", 1), ("secret text", 1), EOFError()]
        draw = torch.nn.init.normal_
        with (
            patch.object(worker, "Narrator", return_value=narrator) as start,
            patch.object(torch.cuda, "is_available", return_value=True),
        ):
            worker.serve_language(connection, "en", "/models/en")
        start.assert_called_once_with("en", Path("/models/en"), "cuda:0")
        self.assertIsNot(torch.nn.init.normal_, draw)
        self.assertEqual(
            [call.args[0] for call in connection.send.call_args_list],
            [(worker.READY, "cuda:0"), (worker.AUDIO, "samples"), (worker.FAILED, "RuntimeError")],
        )


class PocketBackendTests(unittest.TestCase):
    def test_missing_and_damaged_files_name_the_language_and_the_cause(self):
        with tempfile.TemporaryDirectory() as directory:
            pool = backend.PocketTTSBackend(model_root=directory, max_workers=1, gpu_memory=coordinator_without_gpu())
            for _ in range(2):
                with self.assertRaisesRegex(DependencyError, "'fr' is missing: .*model.safetensors"):
                    pool.speak("fr", "Bonjour.")
            path = Path(directory) / "fr" / "model.safetensors"
            path.parent.mkdir()
            path.write_bytes(b"damaged")
            with self.assertRaisesRegex(DependencyError, "'fr' is damaged: .*model.safetensors"):
                pool.speak("fr", "Bonjour.")
        with self.assertRaisesRegex(DependencyError, "DICTATOR_MODEL_ROOT is not set"):
            backend.PocketTTSBackend(model_root="", max_workers=1, gpu_memory=coordinator_without_gpu()).speak("en", "Hello.")

    def test_verified_files_start_one_model_process(self):
        with (
            patch.object(backend, "verify_files") as verify,
            patch.object(backend, "PocketTTSWorker", side_effect=lambda language, *_: FakeWorker(language)) as start,
            self.assertLogs(level="INFO") as logs,
        ):
            pool = backend.PocketTTSBackend(model_root="/models", max_workers=1, gpu_memory=coordinator_without_gpu())
            pool.speak("en", "One.")
            pool.speak("en", "Two.")
        verify.assert_called_once_with("en", Path("/models/en"))
        start.assert_called_once_with("en", Path("/models/en"))
        self.assertIn("loaded pocket_tts for language en on cuda:0 in", logs.output[0])

    def test_a_failed_load_releases_the_idle_models(self):
        workers = []

        def start(language, _):
            if language == "ru" and any(not item.closed for item in workers):
                raise DependencyError("dictator.synthesis.pocket_tts.model_load_failed", "OutOfMemoryError")
            workers.append(FakeWorker(language))
            return workers[-1]

        with patch.object(backend, "verify_files"), patch.object(backend, "PocketTTSWorker", side_effect=start):
            pool = backend.PocketTTSBackend(model_root="/models", max_workers=4, gpu_memory=coordinator_without_gpu())
            for language in ("en", "fr"):
                pool.speak(language, "One.")
            with self.assertRaisesRegex(DependencyError, "OutOfMemoryError"):
                pool.speak("ru", "Раз.")
            self.assertEqual([item.closed for item in workers], [True, True])
            self.assertEqual(pool._live.total(), 0)
            pool.speak("ru", "Раз.")
        self.assertEqual(pool._live, {"en": 0, "fr": 0, "ru": 1})

    def test_model_process_failures_become_named_errors(self):
        process = backend.PocketTTSWorker.__new__(backend.PocketTTSWorker)
        process.language = "es"
        for poll, reply, send_error, cause in (
            (False, None, None, "did not answer in time"),
            (True, EOFError(), None, "process stopped"),
            (True, [(worker.FAILED, "RuntimeError")], None, "RuntimeError"),
            (True, None, BrokenPipeError(), "process stopped"),
        ):
            connection = MagicMock()
            connection.poll.return_value = poll
            connection.recv.side_effect = reply
            connection.send.side_effect = send_error
            process._connection = connection
            with self.subTest(cause=cause), self.assertRaisesRegex(ProcessingError, f"'es' did not speak a chunk: .*{cause}"):
                process.speak("secreto", 626)
        connection = MagicMock()
        connection.recv.return_value = (worker.AUDIO, "samples")
        process._connection = connection
        self.assertEqual(process.speak("Hola.", 626), "samples")

    def test_the_pool_reuses_replaces_and_discards_model_processes(self):
        pool = FakePocketBackend(max_workers=2)
        for language in ("en", "ru", "en"):
            pool.speak(language, "One.")
        self.assertEqual([item.language for item in pool.workers], ["en", "ru"])
        self.assertEqual(pool.workers[1].spoken, [("One.", 1)])
        pool.speak("fr", "Un.")
        self.assertEqual(sorted(item.closed for item in pool.workers), [False, False, True])
        pool.workers[2].error = ProcessingError("code", "failed")
        with self.assertRaises(ProcessingError):
            pool.speak("fr", "Deux.")
        self.assertTrue(pool.workers[2].closed)
        pool.speak("fr", "Trois.")
        self.assertEqual(len(pool.workers), 4)
        self.assertEqual(pool._live.total(), 2)

    def test_a_stopped_idle_process_does_not_fail_the_next_request(self):
        pool = FakePocketBackend(max_workers=1)
        pool.speak("en", "One.")
        pool.workers[0].alive = False
        self.assertEqual(len(pool.speak("en", "One.")), 2400)
        self.assertEqual([item.closed for item in pool.workers], [True, False])
        self.assertEqual(pool._live.total(), 1)

    def test_a_request_waits_for_a_free_model_process(self):
        pool = FakePocketBackend(max_workers=1)
        busy = pool._acquire("en", never_stop)
        results = []
        waiting = threading.Thread(target=lambda: results.append(pool.speak("fr", "Un deux.")))
        waiting.start()
        waiting.join(0.1)
        self.assertEqual(results, [])
        pool._release("en", busy)
        waiting.join(5)
        self.assertEqual(len(results[0]), 4800)
        self.assertTrue(busy.closed)

    def test_a_canceled_request_stops_waiting_and_starts_no_model(self):
        pool = FakePocketBackend(max_workers=1)
        busy = pool._acquire("en", never_stop)
        session = pool.open_session(types.SimpleNamespace(language_code="fr"), lambda: True)
        with self.assertRaises(CanceledError):
            session.synthesise_chunk("Un.")
        pool._release("en", busy)
        self.assertEqual([item.language for item in pool.workers], ["en"])
        self.assertEqual(pool._waiting, {})

    def test_a_language_takes_surplus_idle_processes_from_another_language(self):
        pool = FakePocketBackend(max_workers=4)
        for busy in [pool._acquire("fr", never_stop) for _ in range(4)]:
            pool._release("fr", busy)
        first = pool._acquire("en", never_stop)
        second = pool._acquire("en", never_stop)
        self.assertIsNot(first, second)
        self.assertEqual(pool._live, {"fr": 2, "en": 2})
        self.assertIsNone(pool._usable_worker("en"))  # Both languages keep two processes.

    def test_languages_in_use_at_the_same_time_keep_their_models(self):
        for languages in (("en", "en", "fr", "fr", "ru"), ("en", "en", "en", "en", "ru"), ("en", "en", "fr", "es", "ru")):
            pool = FakePocketBackend(max_workers=4)
            speak = FakeWorker.speak

            def speak_slowly(fake, *arguments):
                time.sleep(0.002)
                return speak(fake, *arguments)

            def run(language):
                for _ in range(20):
                    pool.speak(language, "One.")

            with self.subTest(languages=languages), patch.object(FakeWorker, "speak", speak_slowly):
                threads = [threading.Thread(target=run, args=(language,)) for language in languages]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(20)
                self.assertEqual(sum(len(item.spoken) for item in pool.workers), 100)
                self.assertLessEqual(pool._live.total(), 4)
                self.assertLessEqual(len(pool.workers), 8)


class PocketWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = LocalArtifactStore(self.root / "artifacts")
        self.pool = FakePocketBackend()
        service = SpeechSynthesisService(backends={SynthesisEngine.POCKET_TTS: self.pool})
        self.runtime = types.SimpleNamespace(get_synthesis_service=lambda: service)

    def prepare(self, **options):
        return prepare_synthesis_request(
            self.store,
            **{
                "speaker_artifact_id": "", "text": "One two. Three four.", "text_artifact_id": "",
                "language_code": "en", "max_duration_seconds": 0.0, "include_timeline": True,
                "engine": SynthesisEngine.POCKET_TTS, "speaker_transcript_text": None, **options,
            },
        )  # fmt: skip

    def execute(self, prepared, **options):
        return execute_synthesis_request(
            artifact_store=self.store, execution_runtime=self.runtime, prepared=prepared, **options
        )

    def artifacts(self):
        return [path for path in self.store.root_dir.rglob("*") if path.is_file()]

    def test_incorrect_requests_stop_before_model_access(self):
        for options, code in (
            ({"language_code": ""}, "language_unsupported"),
            ({"language_code": "de"}, "language_unsupported"),
            ({"speaker_artifact_id": "sample"}, "reference_unsupported"),
            ({"speaker_transcript_text": "words"}, "reference_unsupported"),
            ({"preset_speaker": "baya"}, "speaker_unsupported"),
            ({"text_format": SynthesisTextFormat.SSML}, "ssml_unsupported"),
            ({"text": "<speak>Hello.</speak>"}, "ssml_unsupported"),
            ({"text": "\ufeff<speak>Hello.</speak>"}, "ssml_unsupported"),
            ({"text": '<?xml version="1.0"?>\n<speak version="1.1">Hello.</speak>'}, "ssml_unsupported"),
            ({"max_duration_seconds": -5.0}, "duration_invalid"),
            ({"max_duration_seconds": float("nan")}, "duration_invalid"),
            ({"max_duration_seconds": float("inf")}, "duration_invalid"),
            ({"text": "  "}, "missing_text"),
            ({"text": "… !"}, "missing_text"),
        ):
            with self.subTest(options=options), self.assertRaises(ValidationError) as raised:
                self.prepare(**options)
            self.assertTrue(raised.exception.code.endswith(code), raised.exception.code)
        self.assertEqual(self.pool.workers, [])
        self.assertFalse(looks_like_ssml("<speaker> Hello."))

    def test_the_result_has_measured_audio_and_a_continuous_timeline(self):
        text = "\n\n".join(PASSAGES["en"]["paragraphs"])
        prepared = self.prepare(text=text, language_code="en-US", preset_speaker="narrator")
        self.assertEqual(prepared.synthesis_request.language_code, "en")
        outcome = self.execute(prepared)
        self.assertEqual(outcome.chunk_count, len(PASSAGES["en"]["utterances"]))
        self.assertEqual(" ".join(item["content"] for item in outcome.timeline_segments), " ".join(text.split()))
        starts = [item["start"] for item in outcome.timeline_segments]
        ends = [item["end"] for item in outcome.timeline_segments]
        self.assertEqual(starts, [0.0, *ends[:-1]])
        frames = round(outcome.audio_duration_seconds * SAMPLE_RATE_HZ)
        self.assertEqual(wav_info(outcome.audio_record.path), (SAMPLE_RATE_HZ, 1, 2, frames))

    def test_the_stored_audio_keeps_the_dynamics_of_the_narrator(self):
        speak = FakeWorker.speak

        def speak_with_a_quiet_ending(fake, text, seed):
            return speak(fake, text, seed) * (0.05 if text == "Four five." else 0.4)

        text = "One two three.\n\n" * 100 + "Four five."
        with patch.object(FakeWorker, "speak", speak_with_a_quiet_ending):
            outcome = self.execute(self.prepare(text=text))
        spoken = np.concatenate([
            speak_with_a_quiet_ending(FakeWorker("en"), chunk.text, 626) for chunk in narrative_chunks("en", text)
        ])  # fmt: skip
        with wave.open(str(outcome.audio_record.path)) as audio:
            stored = np.frombuffer(audio.readframes(audio.getnframes()), "<i2") / 32768
        self.assertAlmostEqual(np.abs(stored).max(), 10 ** (-1 / 20), delta=0.01)
        np.testing.assert_allclose(stored, spoken * (np.abs(stored).max() / np.abs(spoken).max()), atol=0.002)

    def test_the_number_of_utterances_can_exceed_the_open_file_limit(self):
        limits = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, limits)
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, limits[1]))
        outcome = self.execute(self.prepare(text="One.\n\n" * 300))
        self.assertEqual(outcome.chunk_count, 300)
        self.assertEqual(wav_info(outcome.audio_record.path)[3], 300 * 2400)

    def test_the_duration_limit_keeps_whole_utterances(self):
        text = "\n\n".join(PASSAGES["fr"]["paragraphs"])
        full = self.execute(self.prepare(text=text, language_code="fr"))
        limited = self.execute(self.prepare(text=text, language_code="fr", max_duration_seconds=3.0))
        self.assertLessEqual(limited.audio_duration_seconds, 3.0)
        self.assertLess(limited.chunk_count, full.chunk_count)
        self.assertEqual(limited.timeline_segments, full.timeline_segments[: limited.chunk_count])

    def test_cancellation_and_errors_leave_no_output(self):
        temporary = self.root / "temporary"
        temporary.mkdir()
        with patch.object(tempfile, "tempdir", str(temporary)):
            for answers in ([True], [False, True], [False, False, True]):
                stops = iter(answers)
                with self.subTest(answers=answers), self.assertRaises(CanceledError):
                    self.execute(self.prepare(text="One.\n\nTwo."), should_stop=lambda: next(stops))
            self.pool.load_error = DependencyError("code", "missing")
            self.pool._idle.clear()
            self.pool._live.clear()
            with self.assertRaises(DependencyError):
                self.execute(self.prepare())
            self.assertEqual(self.pool._live.total(), 0)
            self.pool.load_error = None
            finalize = self.store.finalize_artifact

            def fail_for_the_timeline(reservation, **options):
                if reservation.media_type == "application/json":
                    raise OSError("disk full")
                return finalize(reservation, **options)

            with patch.object(self.store, "finalize_artifact", fail_for_the_timeline), self.assertRaises(OSError):
                self.execute(self.prepare())
            self.assertEqual(list(temporary.iterdir()), [])
        self.assertEqual(self.artifacts(), [])

    def test_jobs_match_direct_results_and_stop_when_canceled(self):
        manager = SynthesisJobManager(
            job_store=LocalSynthesisJobStore(self.root / "jobs"), artifact_store=self.store,
            execution_runtime=self.runtime, max_workers=1, max_pending_jobs=4,
        )  # fmt: skip
        self.addCleanup(manager._executor.shutdown)
        text = "\n\n".join(PASSAGES["ru"]["paragraphs"])
        prepared = self.prepare(text=text, language_code="ru")
        direct = self.execute(prepared)
        job = manager.submit(prepared)
        manager._futures.get(job.job_id, MagicMock()).result(20)
        record = manager.get(job.job_id)
        self.assertEqual((record.state, record.engine, record.language_code), (SynthesisJobState.SUCCEEDED, "pocket_tts", "ru"))
        self.assertEqual(record.audio_duration_seconds, direct.audio_duration_seconds)
        self.assertEqual(self.store.get_artifact(record.audio_artifact_id).sha256, direct.audio_record.sha256)
        stored = len(self.artifacts())

        # Cancel during the first chunk, then after the audio is complete.
        for chunk_that_cancels in (1, None):
            job = manager.job_store.create(prepared)
            speak = FakeWorker.speak
            spoken = []

            def speak_and_cancel(fake, *arguments):
                spoken.append(arguments)
                if len(spoken) == chunk_that_cancels:
                    manager.job_store.cancel(job.job_id)
                return speak(fake, *arguments)

            finalize = self.store.finalize_artifact

            def finalize_and_cancel(reservation, **options):
                if chunk_that_cancels is None:
                    manager.job_store.cancel(job.job_id)
                return finalize(reservation, **options)

            manager._pending_jobs += 1
            with (
                patch.object(FakeWorker, "speak", speak_and_cancel),
                patch.object(self.store, "finalize_artifact", finalize_and_cancel),
            ):
                manager._run_job(job.job_id, prepared)
            self.assertEqual(manager.get(job.job_id).state, SynthesisJobState.CANCELED)
            self.assertEqual(len(spoken), chunk_that_cancels or direct.chunk_count)
            self.assertEqual(len(self.artifacts()), stored)

        # A restarted service keeps the finished job and reports the interrupted one.
        interrupted = manager.job_store.create(prepared)
        restarted = SynthesisJobManager(
            job_store=LocalSynthesisJobStore(self.root / "jobs"), artifact_store=self.store,
            execution_runtime=self.runtime, max_workers=1, max_pending_jobs=4,
        )  # fmt: skip
        self.addCleanup(restarted._executor.shutdown)
        self.assertEqual(restarted.get(record.job_id), record)
        failed = restarted.get(interrupted.job_id)
        self.assertEqual((failed.state, failed.engine), (SynthesisJobState.FAILED, "pocket_tts"))
        self.assertEqual(failed.error_code, "dictator.jobs.interrupted")

    def test_requests_at_the_same_time_keep_their_own_voice_and_audio(self):
        results = {}

        def run(language):
            text = "\n\n".join(PASSAGES[language]["paragraphs"])
            results[language] = self.execute(self.prepare(text=text, language_code=language))

        threads = [threading.Thread(target=run, args=(language,)) for language in LANGUAGES]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        for language in LANGUAGES:
            text = "\n\n".join(PASSAGES[language]["paragraphs"])
            alone = self.execute(self.prepare(text=text, language_code=language))
            self.assertEqual(results[language].audio_record.sha256, alone.audio_record.sha256)
            self.assertEqual(results[language].timeline_segments, alone.timeline_segments)
            seeds = {seed for item in self.pool.workers if item.language == language for _, seed in item.spoken}
            self.assertEqual(seeds, {SEEDS[language]})
        same_text = {self.execute(self.prepare(text="123", language_code=language)).audio_record.sha256 for language in LANGUAGES}
        self.assertEqual(len(same_text), 4)

    def test_the_configuration_sets_the_model_directory_and_limits(self):
        config = SynthesisConfig.from_env(
            {"DICTATOR_MODEL_ROOT": "/opt/models", "DICTATOR_POCKET_TTS_MAX_WORKERS": "2"}
        )
        runtime = SpeechExecutionRuntime(synthesis_config=config)
        pool = runtime.get_synthesis_service().backends[SynthesisEngine.POCKET_TTS]
        self.assertEqual((pool._model_root, pool._max_workers), ("/opt/models/pocket_tts", 2))


class PocketPrefetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        use_real_packages(cls)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "voices").mkdir()
        (self.root / "voices" / "en.bin").write_bytes(b"voice")
        digest = prefetch._sha256_file(self.root / "voices" / "en.bin")
        self.files = {
            "model.safetensors": {"url": "https://example.invalid/model", "sha256": digest},
            "stress/nn/model.onnx": {"url": "https://example.invalid/stress", "sha256": digest},
            "voice.bin": {"bundled": "voices/en.bin", "sha256": digest},
        }
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(json.dumps({"en": self.files}))
        download = patch("torch.hub.download_url_to_file", side_effect=lambda _url, path: Path(path).write_bytes(b"voice"))
        download.start()
        self.addCleanup(download.stop)

    def test_the_command_installs_every_engine(self):
        silero = self.root / "out" / "silero" / "v5_6_ru.pt"
        silero.parent.mkdir(parents=True)
        silero.write_bytes(b"old")
        (self.root / "out" / "pocket_tts" / "en").mkdir(parents=True)
        arguments = ["prefetch", "--output-root", str(self.root / "out"), "--silero-ru-model-sha256", ""]
        with (
            patch.object(sys, "argv", arguments),
            patch.object(prefetch, "POCKET_TTS_CATALOG", self.catalog),
        ):
            self.assertEqual(prefetch.main(), 0)
        self.assertEqual(silero.read_bytes(), b"voice")
        installed = self.root / "out" / "pocket_tts" / "en"
        self.assertEqual({name for name in self.files if (installed / name).is_file()}, set(self.files))

    def test_a_file_with_another_digest_is_rejected(self):
        self.files["model.safetensors"]["sha256"] = "0" * 64
        self.catalog.write_text(json.dumps({"en": self.files}))
        with self.assertRaisesRegex(RuntimeError, "pocket_tts digest mismatch"):
            prefetch.prefetch_pocket_tts(self.catalog, self.root / "models")
        with self.assertRaisesRegex(RuntimeError, "silero_ru model digest mismatch"):
            prefetch.prefetch_silero_ru("https://example.invalid", "0" * 64, self.root / "silero.pt")


if __name__ == "__main__":
    unittest.main()
