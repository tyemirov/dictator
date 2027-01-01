"""P003 simulations. These synthetic PCM signals and ballots provide no model scores."""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import csv
import io
import json
from pathlib import Path
import random
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import qualify_higgs_controls as panel
from scripts import qualify_higgs_tts3 as baseline


def signal(level: int, milliseconds: int = 30) -> bytes:
    pair = level.to_bytes(2, "little", signed=True) + (-level).to_bytes(2, "little", signed=True)
    return baseline.encode_wav(pair * (baseline.SAMPLE_RATE_HZ * milliseconds // 2_000))


def table(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def write_table(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def simulate_recordings(corpus: Path) -> None:
    """Fill in the operator's input files without contacting a provider."""
    run_path = corpus / "run.json"
    run = json.loads(run_path.read_text())
    assert run["evidence"] == "simulation"
    assert run["initial_seed"] == 626 and run["duration_cap"] is None
    for index, (role, voice) in enumerate(run["voices"].items(), 1):
        voice.update(speaker_id=f"actor-{index}", revision="take-1", approval=f"grant-{index}",
                     transcript="A simulated narrator.")
        (corpus / f"{role}.wav").write_bytes(signal(index, 10_000))
    for index, listener in enumerate(run["listeners"], 1):
        listener.update(listener_id=f"listener-{index}", approval=f"panel-approval-{index}")
    run_path.write_text(json.dumps(run))
    takes = table(corpus / "takes.csv")
    for index, take in enumerate(takes, 5):
        take["final_seed"] = "626"
        (corpus / take["file"]).write_bytes(signal(index, 500 if "pause" in take["token"] else 30))
    takes[0].update(final_seed="627", refusals="626 silence")
    write_table(corpus / "takes.csv", takes)


def simulate_votes(folder: Path) -> None:
    """Give each controlled clip three simulated votes and passing scores."""
    key = json.loads((folder / "key.json").read_text())
    for reviewer, choices in key["orders"].items():
        path = folder / reviewer / "ratings.csv"
        ratings = table(path)
        assert len(ratings) == len(choices) == 86
        for row, (pair, controlled) in zip(ratings, choices, strict=True):
            row["preference"] = controlled
            for side in ("A", "B"):
                for feature in ("naturalness", "similarity"):
                    row[f"{side}_{feature}"] = "4" if side == controlled else "2"
                row[f"{side}_defects"] = "none"
        write_table(path, ratings)
    path = folder / "pauses.csv"
    pauses = table(path)
    assert len(pauses) == 8
    for row in pauses:
        row["stars_end_ms"] = "100"
        row["above_start_ms"] = "300" if "controlled" in row["file"] else "200"
    write_table(path, pauses)


class ControlPanelTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.corpus = Path(temporary.name) / "corpus"
        self.folder = self.corpus.parent / "panel"
        panel.plan(self.corpus, "simulation")
        simulate_recordings(self.corpus)

    def prepare(self) -> None:
        panel.prepare(self.corpus, self.folder, random.Random(2027))
        simulate_votes(self.folder)

    def test_complete_plan_and_blind_evidence(self) -> None:
        takes = table(self.corpus / "takes.csv")
        self.assertEqual(len(takes), 172)
        self.assertEqual(len({row["file"] for row in takes}), 172)
        self.assertEqual(len({row["token"] for row in takes}), 43)
        for plain, controlled in zip(takes[::2], takes[1::2], strict=True):
            self.assertEqual(plain["format"], "plain_text")
            self.assertNotIn("<|", plain["text"])
            self.assertEqual(controlled["format"], "higgs_control_tokens")
            self.assertIn("<|" + plain["token"] + "|>", controlled["text"])
        self.prepare()
        key = json.loads((self.folder / "key.json").read_text())
        self.assertEqual(len(key["orders"]), 3)
        self.assertEqual(key["takes"][0]["refusals"], "626 silence")
        for reviewer, order in key["orders"].items():
            self.assertEqual({side for _, side in order}, {"A", "B"})
            self.assertEqual(len({pair for pair, _ in order}), 86)
            path = self.folder / reviewer
            self.assertEqual(len(list(path.glob("*.wav"))), 174)
            for private in ("actor-", "grant-", "panel-approval-", "controlled", "<|", "emotion:"):
                self.assertNotIn(private, (path / "ratings.csv").read_text())
        report = panel.score(self.corpus, self.folder)
        self.assertEqual(report["evidence"], "simulation")
        self.assertTrue(report["passed"])
        self.assertEqual(report["successes"],
                         {"emotion": 42, "style": 6, "prosody": 16, "pause": 4, "sound": 18})
        self.assertEqual(report["naturalness"], 4)
        self.assertEqual(report["similarity"], 4)
        self.assertEqual(len(report["pairs"]), 86)
        self.assertEqual(len(report["tokens"]), 43)
        self.assertEqual(report["failed_clips"], [])
        self.assertEqual(report["pairs"]["narrator-033"]["pause_delta_ms"], 100)


    def votes(self, losses: set[str]) -> None:
        """Exactly two evaluators prefer a direction unless the example is tied."""
        key = json.loads((self.folder / "key.json").read_text())
        for index, (reviewer, choices) in enumerate(key["orders"].items()):
            path = self.folder / reviewer / "ratings.csv"
            rows = table(path)
            for row, (pair, side) in zip(rows, choices, strict=True):
                row["preference"] = side if index == 0 or (index == 1 and pair not in losses) else "tie"
            write_table(path, rows)

    def test_all_category_boundaries_and_individual_token_limit(self) -> None:
        self.prepare()
        losses = {f"narrator-{number:03}"
                  for number in [*range(1, 9), 22, 25, 26, 27, 33, 35, 36, 37]}
        self.votes(losses)
        result = panel.score(self.corpus, self.folder)
        self.assertTrue(result["passed"])
        self.assertEqual(result["successes"],
                         {"emotion": 34, "style": 5, "prosody": 13, "pause": 3, "sound": 15})
        for next_loss in (9, 23, 28, 34, 38):
            with self.subTest(next_loss=next_loss):
                self.votes(losses | {f"narrator-{next_loss:03}"})
                failed = panel.score(self.corpus, self.folder)
                self.assertTrue(all(failed["tokens"].values()))
                self.assertFalse(failed["passed"])
        self.votes({"narrator-001", "speaker-001"})
        failed = panel.score(self.corpus, self.folder)
        self.assertEqual(failed["tokens"]["emotion:affection"], 0)
        self.assertEqual(failed["successes"]["emotion"], 40)
        self.assertFalse(failed["passed"])

    def test_pause_vote_and_duration_belong_to_same_pair(self) -> None:
        self.prepare()
        path = self.folder / "pauses.csv"
        rows = table(path)
        rows[1]["above_start_ms"] = "299"
        write_table(path, rows)
        result = panel.score(self.corpus, self.folder)
        self.assertTrue(result["passed"])
        self.assertEqual(result["successes"]["pause"], 3)
        self.assertEqual(result["pairs"]["narrator-033"]["pause_delta_ms"], 99)
        self.votes({"speaker-034"})
        failed = panel.score(self.corpus, self.folder)
        self.assertEqual(failed["successes"]["pause"], 2)
        self.assertFalse(failed["passed"])
        for end, start in [("20", "19"), ("-2", "1"), ("500", "501"), ("", "350")]:
            rows[1].update(stars_end_ms=end, above_start_ms=start)
            write_table(path, rows)
            with self.subTest(end=end, start=start), self.assertRaises(ValueError):
                panel.score(self.corpus, self.folder)

    def test_unrounded_means_only_count_the_controlled_side(self) -> None:
        self.prepare()
        key = json.loads((self.folder / "key.json").read_text())
        position = 0
        for reviewer, choices in key["orders"].items():
            path = self.folder / reviewer / "ratings.csv"
            rows = table(path)
            for row, (_, side) in zip(rows, choices, strict=True):
                row[f"{side}_naturalness"] = "3" if position < 129 else "4"
                position += 1
            write_table(path, rows)
        result = panel.score(self.corpus, self.folder)
        self.assertTrue(result["passed"])
        self.assertEqual(result["naturalness"], 3.5)
        self.assertEqual(result["similarity"], 4)
        first = self.folder / "listener-1" / "ratings.csv"
        for metric in ("naturalness", "similarity"):
            rows = table(first)
            chosen = key["orders"]["listener-1"][0][1]
            column = f"{chosen}_{metric}"
            rows[0][column] = str(int(rows[0][column]) - 1)
            with patch_file(first), self.subTest(metric=metric):
                write_table(first, rows)
                self.assertFalse(panel.score(self.corpus, self.folder)["passed"])

    def test_majority_defect_on_either_clip(self) -> None:
        self.prepare()
        orders = json.loads((self.folder / "key.json").read_text())["orders"]
        for clip in ("plain", "controlled"):
            simulate_votes(self.folder)
            for reviewer, defects in [("listener-1", "clipping|missing_words"), ("listener-2", "spoken_markup")]:
                path = self.folder / reviewer / "ratings.csv"
                rows = table(path)
                for row, (pair, side) in zip(rows, orders[reviewer], strict=True):
                    if pair == "speaker-043":
                        selected = side if clip == "controlled" else {"A": "B", "B": "A"}[side]
                        row[f"{selected}_defects"] = defects
                write_table(path, rows)
                result = panel.score(self.corpus, self.folder)
                self.assertEqual(result["passed"], reviewer == "listener-1")
            self.assertEqual(result["failed_clips"], [f"speaker-043-{clip}.wav"])

    def test_refuse_corrupted_receipts_before_writing_any_assignments(self) -> None:
        path = self.corpus / "takes.csv"
        for key, altered in [("text", "A different sentence."), ("reference", "speaker"), ("file", "other.wav"),
                             ("final_seed", ""), ("final_seed", "630"), ("final_seed", "626"),
                             ("refusals", ""), ("refusals", "627 silence"), ("failure", "failed attempt")]:
            with self.subTest(key=key, altered=altered), patch_file(path), self.assertRaises(ValueError):
                rows = table(path)
                rows[0][key] = altered
                write_table(path, rows)
                panel.prepare(self.corpus, self.folder, random.Random(3))
            self.assertFalse(self.folder.exists())

    def test_reject_unapproved_or_mismatched_inputs(self) -> None:
        path = self.corpus / "run.json"
        run = json.loads(path.read_text())
        for changes in [None, dict(run, evidence="test"), dict(run, revision="different"),
                        dict(run, language="fr"), dict(run, duration_cap=2), dict(run, initial_seed=625),
                        dict(run, listeners=run["listeners"][:2]),
                        dict(run, listeners=run["listeners"][:2] + run["listeners"][:1]),
                        dict(run, voices=dict.fromkeys(("speaker", "narrator"), run["voices"]["narrator"]))]:
            with self.subTest(change=changes), patch_file(path), self.assertRaises(ValueError):
                path.write_text(json.dumps(changes))
                panel.prepare(self.corpus, self.folder, random.Random(5))
        for role, field in [("speaker", "approval"), ("narrator", "revision"), ("narrator", "transcript")]:
            changed = json.loads(path.read_text())
            changed["voices"][role][field] = " "
            with self.subTest(role=role, field=field), patch_file(path), self.assertRaises(ValueError):
                path.write_text(json.dumps(changed))
                panel.prepare(self.corpus, self.folder, random.Random(5))
        run["voices"]["speaker"]["transcript"] = "<|emotion:fear|>A cue"
        path.write_text(json.dumps(run))
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()) as error:
            panel.main(["prepare", str(self.corpus), str(self.folder)])
        self.assertEqual(raised.exception.code, 2)
        self.assertNotIn("A cue", error.getvalue())
        self.assertFalse(self.folder.exists())

    def test_reject_duplicate_short_long_empty_or_truncated_pcm(self) -> None:
        path = self.corpus / "narrator.wav"
        for invalid in [signal(2, 10_000), signal(1, 9_999), signal(1, 25_001), signal(1, 0),
                        signal(1, 10_100)[:-10]]:
            with patch_file(path), self.assertRaises(ValueError):
                path.write_bytes(invalid)
                panel.prepare(self.corpus, self.folder, random.Random(6))
            self.assertFalse(self.folder.exists())

    def test_bind_every_answer_to_the_original_assignment(self) -> None:
        self.prepare()
        path = self.folder / "listener-1" / "ratings.csv"
        expected = table(path)
        changes = [{"preference": ""}, {"preference": "a"}, {"A_naturalness": "0"}, {"B_similarity": "6"},
                   {"A_defects": "none|clipping"}, {"B_defects": "unknown"}, {"trial": "different"},
                   {"words": "unrelated"}, {"reference": "another.wav"}, {"new": "unexpected"}]
        for change in changes:
            with self.subTest(change=change), patch_file(path), self.assertRaises(ValueError):
                write_table(path, [dict(expected[0], **change), *expected[1:]])
                panel.score(self.corpus, self.folder)
        for altered in [expected[1:], expected * 2, [expected[1]] + expected[1:],
                        table(self.folder / "listener-2" / "ratings.csv")]:
            with patch_file(path), self.assertRaises(ValueError):
                write_table(path, altered)
                panel.score(self.corpus, self.folder)
        for filename in ("voice-1.wav", "listener-1-001-A.wav"):
            recording = path.parent / filename
            with patch_file(recording), self.assertRaisesRegex(ValueError, "assigned recording"):
                recording.write_bytes(signal(7))
                panel.score(self.corpus, self.folder)
        with self.assertRaises(FileExistsError):
            panel.prepare(self.corpus, self.folder, random.Random(2))
        self.assertTrue(panel.score(self.corpus, self.folder)["passed"])

    def test_reject_altered_permutations_grants_and_classification(self) -> None:
        self.prepare()
        path = self.folder / "key.json"
        key = json.loads(path.read_text())
        order = key["orders"]["listener-1"]
        for invalid in (None, key["orders"]["listener-2"][:4], [["speaker-002", "C"]] * 86,
                        [order[1], *order[1:]]):
            with patch_file(path), self.assertRaisesRegex(ValueError, "permutation"):
                key["orders"]["listener-1"] = invalid
                path.write_text(json.dumps(key))
                panel.score(self.corpus, self.folder)
        run_path = self.corpus / "run.json"
        for field, value in (("evidence", "evaluation"), ("approval", "withdrawn")):
            with patch_file(run_path), self.assertRaisesRegex(ValueError, "approved run"):
                run = json.loads(run_path.read_text())
                if field == "evidence":
                    run[field] = value
                else:
                    run["voices"]["speaker"][field] = value
                run_path.write_text(json.dumps(run))
                panel.score(self.corpus, self.folder)

    def test_main_labels_simulations_in_the_report_and_preserves_the_private_key(self) -> None:
        corpus = self.corpus.parent / "second-simulation"
        with patch.object(sys, "argv", [panel.__file__, "plan", str(corpus), "--evidence", "simulation"]), \
                self.assertRaises(SystemExit) as exited:
            runpy.run_path(panel.__file__, run_name="__main__")
        self.assertEqual(exited.exception.code, 0)
        simulate_recordings(corpus)
        with patch.object(random, "SystemRandom", return_value=random.Random(123)):
            self.assertEqual(panel.main(["prepare", str(corpus), str(self.folder)]), 0)
        simulate_votes(self.folder)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(panel.main(["score", str(corpus), str(self.folder)]), 0)
        self.assertEqual(json.loads(output.getvalue())["evidence"], "simulation")
        for private in ("grant-1", "actor-1", "A simulated narrator.", "panel-approval-"):
            self.assertNotIn(private, output.getvalue())

    def test_fixture_selection_rejects_a_missing_token(self) -> None:
        with patch.dict(panel.CONTRACT, valid=panel.CONTRACT["valid"][1:]), self.assertRaises(ValueError):
            panel.cases()


@contextlib.contextmanager
def patch_file(path: Path) -> Iterator[None]:
    saved = path.read_bytes()
    try:
        yield
    finally:
        path.write_bytes(saved)
