"""Prepare and score P003 listening tests from private, already generated WAV files."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
import io
import json
from pathlib import Path
import random
import sys
from typing import Iterable
import wave

from dictator.runtime import ValidationError
from dictator.synthesis.higgs.controls import TOKEN_GROUPS, require_plain
from dictator.synthesis.models import SynthesisTextFormat
from scripts import qualify_higgs_tts3 as baseline

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "docs/higgs-controls-v1.json").read_text(encoding="utf-8"))
ROLES = ("narrator", "speaker")
REVIEWERS = ("listener-1", "listener-2", "listener-3")
SIDES = ("A", "B")
READINGS = ("plain", "controlled")
MINIMUM = {"emotion": 34, "style": 5, "prosody": 13, "pause": 3, "sound": 15}
DEFECTS = {"spoken_markup", "missing_words", "invented_phrase", "repeated_cue", "clipping"}
TAKES = "takes.csv"
KEY = "key.json"
RUN = "run.json"
RATINGS = "ratings.csv"
PAUSES = "pauses.csv"
Row = dict[str, str]


@dataclass(frozen=True)
class Pair:
    name: str
    role: str
    token: str
    plain: str
    controlled: str

    @property
    def group(self) -> str:
        group = TOKEN_GROUPS[self.token]
        return "prosody" if group in {"speed", "pitch", "expressive"} else group

    def filename(self, reading: str) -> str:
        return f"{self.name}-{reading}.wav"


def cases() -> dict[str, Pair]:
    """Use just the single-token fixtures, in contract order, for both references."""
    fixtures = [row for row in CONTRACT["valid"] if row["name"] in TOKEN_GROUPS]
    if len(fixtures) != 43 or {row["name"] for row in fixtures} != TOKEN_GROUPS.keys():
        raise ValueError("P003 needs one fixture per approved control")
    pairs = {}
    for index, fixture in enumerate(fixtures, 1):
        plain, = fixture["timeline"]
        for role in ROLES:
            name = f"{role}-{index:03}"
            pairs[name] = Pair(name, role, fixture["name"], plain, fixture["text"])
    return pairs


PAIRS = cases()


def take_rows() -> Iterable[Row]:
    for pair in PAIRS.values():
        for kind, target in zip(READINGS, (pair.plain, pair.controlled), strict=True):
            yield dict(file=pair.filename(kind), reference=pair.role, token=pair.token,
                       format=SynthesisTextFormat.PLAIN_TEXT.value if kind == "plain" else CONTRACT["format"],
                       text=target,
                       final_seed="", refusals="", failure="")


def write_csv(path: Path, rows: list[Row]) -> None:
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path, template: list[Row]) -> list[Row]:
    """Bind the editable responses to the original files, trials and columns."""
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != list(template[0]):
            raise ValueError(f"{path.name} has different columns")
        rows = list(reader)
    for expected, row in zip(template, rows, strict=True):
        if None in row or None in row.values() or any(value and row[key] != value for key, value in expected.items()):
            raise ValueError(f"{path.name} has an incomplete or changed assignment")
    return rows


def run_template(evidence: str) -> dict:
    if evidence not in ("simulation", "evaluation"):
        raise ValueError("expected a simulation or evaluation")
    return dict(evidence=evidence, model=CONTRACT["model"], revision=CONTRACT["revision"],
                language="en", sample_rate_hz=baseline.SAMPLE_RATE_HZ, sampling=baseline.SAMPLING,
                initial_seed=baseline.SEED, duration_cap=None,
                voices={role: dict(speaker_id="", revision="", approval="", transcript="") for role in ROLES},
                listeners=[dict(listener_id="", approval="") for _ in REVIEWERS])


def plan(corpus: Path, evidence: str) -> None:
    """Create a private operator record and list all 172 required recordings."""
    run = run_template(evidence)
    corpus.mkdir()
    (corpus / RUN).write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    write_csv(corpus / TAKES, list(take_rows()))


def read_run(corpus: Path) -> dict:
    run = json.loads((corpus / RUN).read_text(encoding="utf-8"))
    if not isinstance(run, dict):
        raise ValueError("missing P003 record")
    template = run_template(run.get("evidence"))
    listeners, voices = run.get("listeners"), run.get("voices")
    if (not isinstance(listeners, list) or len(listeners) != len(REVIEWERS)
            or not isinstance(voices, dict) or voices.keys() != template["voices"].keys()
            or run != dict(template, voices=voices, listeners=listeners)):
        raise ValueError("incorrect generation settings or panel size")
    for rows, fields, identity in (
        (voices.values(), template["voices"]["narrator"].keys(), "speaker_id"),
        (listeners, template["listeners"][0].keys(), "listener_id"),
    ):
        identities = set()
        for row in rows:
            if (not isinstance(row, dict) or row.keys() != fields
                    or any(not isinstance(value, str) or not value.strip() for value in row.values())):
                raise ValueError(f"missing {identity}, approval or reference information")
            if row[identity].strip() in identities:
                raise ValueError(f"duplicate {identity}")
            identities.add(row[identity].strip())
    for voice in voices.values():
        require_plain("reference", voice["transcript"])
    return run


def canonical_audio(path: Path) -> bytes:
    """Verify complete PCM and strip incidental WAV metadata before blinding."""
    content = path.read_bytes()
    seconds = baseline.wav_seconds(content)
    with wave.open(io.BytesIO(content)) as recording:
        frames = recording.readframes(recording.getnframes())
        if not seconds or len(frames) != 2 * recording.getnframes():
            raise ValueError(f"empty or truncated recording {path.name}")
    return baseline.encode_wav(frames)


@dataclass(frozen=True)
class Corpus:
    run: dict
    takes: list[Row]
    audio: dict[str, bytes]

    @classmethod
    def read(cls, root: Path) -> Corpus:
        run = read_run(root)
        audio = {role: canonical_audio(root / f"{role}.wav") for role in ROLES}
        if audio["narrator"] == audio["speaker"] or any(
                not 10 <= baseline.wav_seconds(clip) <= 25 for clip in audio.values()):
            raise ValueError("use two distinct 10–25 second references")
        takes = read_csv(root / TAKES, list(take_rows()))
        seeds = [str(baseline.SEED + index) for index in range(baseline.SPEECH_ATTEMPTS)]
        for row in takes:
            name = row["file"]
            if row["failure"].strip():
                raise ValueError(f"failed generation {name} disqualifies this run")
            seed = row["final_seed"]
            refusals = row["refusals"].split("|") if row["refusals"] else []
            previous = [reason.partition(" ")[0] for reason in refusals]
            if (seed not in seeds or previous != seeds[:seeds.index(seed)]
                    or any(not reason.partition(" ")[2].strip() for reason in refusals)):
                raise ValueError(f"record the final seed and retry reasons for {name}")
            audio[name] = canonical_audio(root / name)
        return cls(run, takes, audio)


def pause_rows() -> list[Row]:
    return [dict(file=pair.filename(kind), stars_end_ms="", above_start_ms="")
            for pair in PAIRS.values() if pair.group == "pause" for kind in READINGS]


def trial_sheet(reviewer: str, order: list[list[str]]) -> list[Row]:
    questions = []
    for index, (name, _) in enumerate(order, 1):
        pair = PAIRS[name]
        direction = pair.token.split(":")[1].replace("_", " ")
        questions.append(dict(trial=f"{reviewer}-{index:03}", reference=f"voice-{ROLES.index(pair.role)+1}.wav",
                              direction=direction, words=pair.plain, preference="",
                              A_naturalness="", A_similarity="", A_defects="",
                              B_naturalness="", B_similarity="", B_defects=""))
    return questions


def recordings(source: Corpus, questions: list[Row], order: list[list[str]]) -> Iterable[tuple[str, bytes]]:
    for index, role in enumerate(ROLES, 1):
        yield f"voice-{index}.wav", source.audio[role]
    for question, (name, controlled) in zip(questions, order, strict=True):
        for side in SIDES:
            filename = PAIRS[name].filename("controlled" if side == controlled else "plain")
            yield f"{question['trial']}-{side}.wav", source.audio[filename]


def prepare(corpus: Path, folder: Path, generator: random.Random) -> None:
    """Give each listener a separate random trial order and side assignment."""
    source = Corpus.read(corpus)
    folder.mkdir()
    orders = {}
    for reviewer in REVIEWERS:
        names = list(PAIRS)
        generator.shuffle(names)
        order = [[name, generator.choice(SIDES)] for name in names]
        orders[reviewer] = order
        destination = folder / reviewer
        destination.mkdir()
        questions = trial_sheet(reviewer, order)
        write_csv(destination / RATINGS, questions)
        for filename, content in recordings(source, questions, order):
            (destination / filename).write_bytes(content)
    write_csv(folder / PAUSES, pause_rows())
    key = dict(run=source.run, takes=source.takes, orders=orders)
    (folder / KEY).write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")


def read_orders(source: Corpus, folder: Path) -> dict[str, list[list[str]]]:
    key = json.loads((folder / KEY).read_text(encoding="utf-8"))
    orders = key.get("orders") if isinstance(key, dict) else None
    if (not isinstance(orders, dict) or set(orders) != set(REVIEWERS)
            or key != dict(run=source.run, takes=source.takes, orders=orders)):
        raise ValueError("panel differs from the approved run")
    for order in orders.values():
        if (not isinstance(order, list) or len(order) != len(PAIRS)
                or not all(isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
                           and item[1] in SIDES for item in order)
                or {item[0] for item in order} != PAIRS.keys()):
            raise ValueError("invalid panel permutation")
    return orders


def pause_deltas(source: Corpus, folder: Path) -> dict[str, int]:
    gaps = {}
    for row in read_csv(folder / PAUSES, pause_rows()):
        filename = row["file"]
        end, start = int(row["stars_end_ms"]), int(row["above_start_ms"])
        if not 0 <= end <= start <= baseline.wav_seconds(source.audio[filename]) * 1000:
            raise ValueError(f"invalid pause boundaries for {filename}")
        gaps[filename] = start - end
    return {pair.name: gaps[pair.filename("controlled")] - gaps[pair.filename("plain")]
            for pair in PAIRS.values() if pair.group == "pause"}


def score(corpus: Path, folder: Path) -> dict:
    """Apply every P003 threshold to the same complete, verified panel."""
    source = Corpus.read(corpus)
    deltas = pause_deltas(source, folder)
    votes: Counter[str] = Counter()
    flags: Counter[str] = Counter()
    naturalness = similarity = 0
    for reviewer, order in read_orders(source, folder).items():
        location = folder / reviewer
        questions = trial_sheet(reviewer, order)
        for filename, content in recordings(source, questions, order):
            if (location / filename).read_bytes() != content:
                raise ValueError(f"{filename} differs from the assigned recording")
        answers = read_csv(location / RATINGS, questions)
        for row, (name, controlled) in zip(answers, order, strict=True):
            if row["preference"] not in (*SIDES, "tie"):
                raise ValueError(f"invalid preference for {row['trial']}")
            votes[name] += row["preference"] == controlled
            for side in SIDES:
                ratings = [row[f"{side}_{measure}"] for measure in ("naturalness", "similarity")]
                defect = row[f"{side}_defects"]
                problems = set() if defect == "none" else set(defect.split("|"))
                if not problems <= DEFECTS or not all(rating in ("1", "2", "3", "4", "5") for rating in ratings):
                    raise ValueError(f"invalid clip rating for {row['trial']} {side}")
                reading = "controlled" if side == controlled else "plain"
                flags[PAIRS[name].filename(reading)] += bool(problems)
                if side == controlled:
                    naturalness += int(ratings[0])
                    similarity += int(ratings[1])

    successes = dict.fromkeys(MINIMUM, 0)
    tokens = dict.fromkeys(TOKEN_GROUPS, 0)
    details = {}
    for name, pair in PAIRS.items():
        preferred = votes[name] >= 2
        tokens[pair.token] += preferred
        successes[pair.group] += preferred and (pair.group != "pause" or deltas[name] >= 100)
        details[name] = dict(token=pair.token, votes=votes[name], pause_delta_ms=deltas.get(name))
    total = len(REVIEWERS) * len(PAIRS)
    failed_clips = sorted(filename for filename, count in flags.items() if count >= 2)
    passed = (all(successes[group] >= limit for group, limit in MINIMUM.items()) and all(tokens.values())
              and naturalness >= total * 3.5 and similarity >= total * 4 and not failed_clips)
    return dict(evidence=source.run["evidence"], revision=source.run["revision"], pairs=details,
                successes=successes, tokens=tokens, naturalness=naturalness / total,
                similarity=similarity / total, failed_clips=failed_clips, passed=passed)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="step", required=True)
    planner = commands.add_parser("plan")
    planner.add_argument("corpus", type=Path)
    planner.add_argument("--evidence", choices=("simulation", "evaluation"), required=True)
    for command in ("prepare", "score"):
        step = commands.add_parser(command)
        step.add_argument("corpus", type=Path)
        step.add_argument("panel", type=Path)
    options = parser.parse_args(arguments)
    try:
        if options.step == "plan":
            plan(options.corpus, options.evidence)
        elif options.step == "prepare":
            prepare(options.corpus, options.panel, random.SystemRandom())
        else:
            report = score(options.corpus, options.panel)
            json.dump(report, sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0 if report["passed"] else 1
    except (ValueError, OSError, ValidationError, EOFError, wave.Error, csv.Error) as problem:
        parser.error(str(problem))
    return 0


if __name__ == "__main__":
    sys.exit(main())
