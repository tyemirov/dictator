"""Shared controls contract, target words, and model request boundaries."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from dictator.runtime import ValidationError
from dictator.storage import LocalArtifactStore
from dictator.synthesis import workflow
from dictator.synthesis.higgs import controls
from dictator.synthesis.models import SynthesisEngine, SynthesisTextFormat

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "docs/higgs-controls-v1.json").read_text(encoding="utf-8"))


class HiggsControlTests(unittest.TestCase):
    def setUp(self) -> None:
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
            include_timeline=True,
            engine=SynthesisEngine.HIGGS_TTS3,
            speaker_transcript_text="Words of the speaker.",
            text_format=SynthesisTextFormat.HIGGS_CONTROL_TOKENS,
        )
        return workflow.prepare_synthesis_request(self.store, **{**options, **changes}).synthesis_request

    def test_the_catalog_matches_the_qualified_revision_and_has_paired_examples(self) -> None:
        catalog = json.loads((ROOT / "dictator/synthesis/higgs/catalog.json").read_text())
        self.assertEqual(CONTRACT["revision"], catalog["revision"])
        self.assertEqual(CONTRACT["model"], catalog["repository"])
        self.assertEqual(CONTRACT["format"], SynthesisTextFormat.HIGGS_CONTROL_TOKENS.value)
        names = {f"{family}:{value}" for family, values in CONTRACT["tokens"].items() for value in values}
        self.assertEqual(len(names), 43)
        self.assertEqual(names, set(controls.TOKEN_GROUPS))
        for group in ("valid", "invalid"):
            self.assertTrue(names.issubset({case["name"] for case in CONTRACT[group]}))

    def test_every_valid_example_has_the_specified_timeline(self) -> None:
        for case in CONTRACT["valid"]:
            with self.subTest(case=case["name"]):
                request = self.prepare(text=case["text"])
                chunks = controls.controlled_chunks(request.language_code, request.text)
                self.assertEqual([chunk.timeline_text for chunk in chunks], case["timeline"])
                rendered = "".join("".join(chunk.text.split()) for chunk in chunks)
                self.assertEqual(rendered, "".join(case["text"].split()))

    def test_french_closing_guillemet_stays_with_the_previous_sentence(self) -> None:
        for space in (" ", "\u00a0", "\u202f"):
            with self.subTest(space=space):
                phrase = f"«{space}Léo{space}?{space}»"
                tag = "<|prosody:expressive_high|>"
                text = f"{phrase} {tag}{phrase}"
                request = self.prepare(language_code="fr", text=text)
                chunks = controls.controlled_chunks(request.language_code, request.text)
                self.assertEqual([chunk.text for chunk in chunks], ["« Léo ? »", tag + "« Léo ? »"])
                self.assertEqual([chunk.timeline_text for chunk in chunks], ["« Léo ? »"] * 2)
                with self.assertRaises(ValidationError) as caught:
                    self.prepare(language_code="fr", text=f"{phrase} <|prosody:pause|>{phrase}")
                self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_placement")

    def test_pauses_cannot_bridge_a_sentence_boundary(self) -> None:
        for text in (
            "Night.<|prosody:pause|> Stars!",
            "Night. <|prosody:pause|><|emotion:awe|>Stars!",
            "“Night.”<|prosody:pause|> Stars!",
            "Night\n<|prosody:pause|> Stars!",
        ):
            with self.subTest(text=text), self.assertRaises(ValidationError) as caught:
                self.prepare(text=text)
            self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_placement")

    def test_each_invalid_example_has_one_stable_error(self) -> None:
        for case in CONTRACT["invalid"]:
            with self.subTest(case=case["name"]):
                options = {
                    case.get("field", "text"): case["text"],
                    "text_format": SynthesisTextFormat(case.get("format", CONTRACT["format"])),
                    "engine": SynthesisEngine(case.get("engine", "higgs_tts3")),
                }
                with self.assertRaises(ValidationError) as caught:
                    self.prepare(**options)
                self.assertEqual(caught.exception.code, case["code"])

    def test_pocket_and_silero_reject_reserved_tokens_after_resolving_artifacts(self) -> None:
        for engine in (SynthesisEngine.POCKET_TTS, SynthesisEngine.SILERO_RU):
            for text_format in (SynthesisTextFormat.AUTO, SynthesisTextFormat.PLAIN_TEXT):
                options = dict(engine=engine, language_code="ru", speaker_artifact_id="",
                               speaker_transcript_text=None, text_format=text_format)
                self.assertEqual(self.prepare(text="Тихо.", **options).text, "Тихо.")
                for text in ("<|emotion:awe|>Тихо.", "＜｜emotion:awe｜＞Тихо.", "Тихо. |>", "<\t|Тихо."):
                    artifact = self.store.write_artifact([text.encode()], filename="story.txt", media_type="text/plain")
                    for target in ({"text": text}, {"text_artifact_id": artifact.artifact_id}):
                        with self.subTest(engine=engine, text_format=text_format, target=target):
                            with self.assertRaises(ValidationError) as caught:
                                self.prepare(**options, **target)
                            self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_token_unsupported")
        for text_format in (SynthesisTextFormat.AUTO, SynthesisTextFormat.SSML):
            text = "<speak>Тихо.</speak>"
            self.assertEqual(self.prepare(engine=SynthesisEngine.SILERO_RU, text=text, language_code="ru",
                                          speaker_artifact_id="", speaker_transcript_text=None,
                                          text_format=text_format).text, text)

    def test_artifact_controls_are_checked_before_execution(self) -> None:
        artifact = self.store.write_artifact([b"<|voice:wrong|>Hi!"], filename="story.txt", media_type="text/plain")
        with self.assertRaises(ValidationError) as caught:
            self.prepare(text_artifact_id=artifact.artifact_id)
        self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_unknown")

    def test_long_sentences_repeat_delivery_and_protect_the_inline_phrases(self) -> None:
        prefix = "<|emotion:awe|><|style:whispering|>"
        pause = "wait <|prosody:pause|> now"
        sound = "<|sfx:cough|>Ahem,"
        body = "a " * 197 + pause + " " + "b " * 193 + sound + " listen."
        chunks = controls.controlled_chunks("en", prefix + body)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertEqual(" ".join(part.text.removeprefix(prefix) for part in chunks), body)
        self.assertEqual(sum(pause in part.text for part in chunks), 1)
        self.assertEqual(sum(sound in part.text for part in chunks), 1)
        for chunk in chunks:
            self.assertTrue(chunk.text.startswith(prefix))
            self.assertLessEqual(len(chunk.timeline_text), 400)
            self.assertNotIn("<|", chunk.timeline_text)
        dense = controls.controlled_chunks("zh", prefix + "字" * 260)
        self.assertEqual([chunk.text for chunk in dense], [prefix + "字" * 130] * 2)
        with self.assertRaises(ValidationError) as caught:
            self.prepare(language_code="zh", text="<|sfx:humming|>" + "字" * 131)
        self.assertEqual(caught.exception.code, "dictator.synthesis.higgs_tts3.control_span_too_long")

    def test_a_pause_next_to_a_separate_dash_keeps_both_spoken_words_in_its_chunk(self) -> None:
        controlled = "wait — <|prosody:pause|> now"
        body = "a " * 197 + controlled
        chunks = controls.controlled_chunks("en", body)
        self.assertEqual(chunks[-1].text, controlled)
        for chunk in chunks:
            self.assertEqual(controls.controlled_chunks("en", chunk.text), (chunk,))
