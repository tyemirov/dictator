#!/usr/bin/env python3
"""Measure Higgs TTS 3 voice cloning on one GPU for I001.

Run it in a temporary container from the Dictator GPU image. The steps are:

  reference  Speak the reference clips with the synthetic Pocket TTS narrator.
  higgs      Start `sgl-omni serve` from its own Python environment and measure it.
  score      Transcribe all speech with Whisper and count the word errors.

I011 removed the Qwen3 step with its backend. The score step still reads the Qwen3 audio of I001.

Each step writes its results to the output directory. The clips contain no
recording of a real person.
"""

from __future__ import annotations

import argparse
import array
import base64
from dataclasses import dataclass
import http.client
import io
import json
import logging
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dictator.synthesis.text import split_into_sentences  # noqa: E402

HOST = "127.0.0.1"
SPEECH_PATH = "/v1/audio/speech"
SAMPLE_RATE_HZ = 24_000
FRAMES_PER_SECOND = 25
MODEL_NAME = "higgs-tts-3"
# At the temperature of 0.8 in the Boson examples, the model frequently stays in silence after a sentence.
SAMPLING = {"temperature": 1.0, "top_k": 50}
SEED = 626
SPEECH_ATTEMPTS = 4
# Normal speech needs approximately 1.6 frames for each character. More than 4 shows speech that does not end.
MAXIMUM_FRAMES_PER_CHARACTER = 4
MINIMUM_TOKEN_LIMIT = 200
MAXIMUM_SILENCE_SECONDS = 2.0
SILENCE_LEVEL = 10 ** (-50 / 20)
LENGTH_PROBE_CHARACTERS = (100, 200, 300, 400, 600, 900)
LENGTH_PROBE_SEEDS = 6
BULGARIAN_PASSAGE = (
    "Мила слезе до реката, преди да изгрее слънцето, и тревата още беше бяла от слана. "
    "„Чу ли това?“ прошепна Мила. „Нещо се размърда зад старата воденица.“ "
    "Над водата имаше три камъка и всеки от тях беше покрит с мъх."
)


@dataclass(frozen=True)
class Passage:
    """One text and the reference clip that gives its voice."""

    name: str
    language: str
    reference_language: str
    chunks: tuple[str, ...]

    @property
    def text(self) -> str:
        return " ".join(self.chunks)


def pack_sentences(text: str, character_limit: int) -> tuple[str, ...]:
    """Join complete sentences into chunks of at most `character_limit` characters."""
    chunks: list[list[str]] = [[]]
    for sentence in split_into_sentences(" ".join(text.split())):
        if chunks[-1] and len(" ".join([*chunks[-1], sentence])) > character_limit:
            chunks.append([])
        chunks[-1].append(sentence)
    return tuple(" ".join(chunk) for chunk in chunks if chunk)


def long_text(language: str) -> str:
    return (ROOT / "tests" / "pocket_tts_long" / f"{language}.txt").read_text(encoding="utf-8")


def reference_text(language: str) -> str:
    passages = json.loads((ROOT / "tests" / "pocket_tts_passages.json").read_text(encoding="utf-8"))
    return " ".join(passages[language]["utterances"][:3])


def comparison_passages(character_limit: int) -> tuple[Passage, ...]:
    """Return a short and a long passage for each language that both engines can clone."""
    passages = [Passage("bg-short", "bg", "en", (BULGARIAN_PASSAGE,))]
    for language in ("en", "fr", "es", "ru"):
        paragraphs = long_text(language).split("\n\n")
        passages.append(Passage(f"{language}-short", language, language, (" ".join(paragraphs[0].split()),)))
        long_chunks = pack_sentences(" ".join(paragraphs[1:9]), character_limit)
        passages.append(Passage(f"{language}-long", language, language, long_chunks))
    return tuple(passages)


def words(text: str) -> list[str]:
    plain = "".join(
        character for character in unicodedata.normalize("NFD", text.lower()) if character != "\N{COMBINING ACUTE ACCENT}"
    )
    return re.findall(r"\w+", unicodedata.normalize("NFC", plain).replace("ё", "е"))


def word_error_rate(expected: str, actual: str) -> float:
    """Return the word edit distance divided by the number of expected words."""
    expected_words, actual_words = words(expected), words(actual)
    distances = list(range(len(actual_words) + 1))
    for row, expected_word in enumerate(expected_words, start=1):
        diagonal, distances[0] = distances[0], row
        for column, actual_word in enumerate(actual_words, start=1):
            substitution = diagonal + (expected_word != actual_word)
            diagonal = distances[column]
            distances[column] = min(substitution, distances[column] + 1, distances[column - 1] + 1)
    return distances[-1] / len(expected_words)


def wav_seconds(content: bytes) -> float:
    """Return the duration of a 24 kHz mono 16-bit WAV file. Reject each other format."""
    with wave.open(io.BytesIO(content)) as recording:
        actual = (recording.getframerate(), recording.getnchannels(), recording.getsampwidth())
        if actual != (SAMPLE_RATE_HZ, 1, 2):
            raise ValueError(f"unexpected WAV format (rate, channels, bytes): {actual}")
        return len(recording.readframes(recording.getnframes())) / 2 / SAMPLE_RATE_HZ


def longest_silence_seconds(content: bytes) -> float:
    """Return the longest time during which the level stays below -50 dBFS, in steps of 50 ms."""
    with wave.open(io.BytesIO(content)) as recording:
        samples = array.array("h", recording.readframes(recording.getnframes()))
    window = SAMPLE_RATE_HZ // 20
    longest = current = 0
    for start in range(0, len(samples) - window + 1, window):
        power = sum(sample * sample for sample in samples[start : start + window]) / window
        current = current + 1 if power < (SILENCE_LEVEL * 32768) ** 2 else 0
        longest = max(longest, current)
    return longest / 20


def join_wavs(parts: list[bytes], pause_seconds: float = 0.35) -> bytes:
    pause = bytes(2 * int(SAMPLE_RATE_HZ * pause_seconds))
    frames = []
    for part in parts:
        with wave.open(io.BytesIO(part)) as recording:
            frames.append(recording.readframes(recording.getnframes()))
    return encode_wav(pause.join(frames))


def encode_wav(frames: bytes) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(2)
        recording.setframerate(SAMPLE_RATE_HZ)
        recording.writeframes(frames)
    return output.getvalue()


def used_gpu_memory_mib() -> int:
    """Return the used memory of the complete GPU, which includes other services."""
    command = ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]
    return int(subprocess.check_output(command, text=True).strip())


class PeakMemory:
    """Record the highest used GPU memory while the context is open."""

    def __init__(self, read, interval_seconds: float = 0.25) -> None:
        self._read = read
        self._interval_seconds = interval_seconds
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self.mib = 0

    def _watch(self) -> None:
        while True:
            self.mib = max(self.mib, self._read())
            if self._done.wait(self._interval_seconds):
                return

    def __enter__(self) -> "PeakMemory":
        self._thread.start()
        return self

    def __exit__(self, *exception) -> None:
        self._done.set()
        self._thread.join()


def wait_for_memory(limit_mib: int, timeout_seconds: float, read=used_gpu_memory_mib) -> float | None:
    """Return the seconds until the used memory is at most the limit, or None after the timeout."""
    started = time.monotonic()
    while read() > limit_mib:
        if time.monotonic() - started > timeout_seconds:
            return None
        time.sleep(0.1)
    return time.monotonic() - started


class HiggsServer:
    """One `sgl-omni serve` process group on a loopback port."""

    def __init__(self, command: list[str], port: int, log_path: Path, environment: dict[str, str]) -> None:
        self.port = port
        self._log_path = log_path
        with log_path.open("wb") as log:
            self.process = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=environment
            )

    def wait_until_ready(self, timeout_seconds: float) -> float:
        started = time.monotonic()
        while time.monotonic() - started < timeout_seconds:
            if self.process.poll() is not None:
                raise RuntimeError(f"the server stopped with code {self.process.returncode}. Read {self._log_path}")
            try:
                with urllib.request.urlopen(f"http://{HOST}:{self.port}/health", timeout=5):
                    return time.monotonic() - started
            except OSError:
                time.sleep(0.5)
        raise TimeoutError(f"the server was not ready after {timeout_seconds} s. Read {self._log_path}")

    def speak(self, body: dict[str, object], timeout_seconds: float = 300.0) -> bytes:
        request = urllib.request.Request(
            f"http://{HOST}:{self.port}{SPEECH_PATH}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"HTTP {error.code}: {error.read()[:500]!r}") from error

    def cancel_after(self, body: dict[str, object], seconds: float) -> None:
        """Close the connection while the server generates speech."""
        connection = http.client.HTTPConnection(HOST, self.port)
        connection.request("POST", SPEECH_PATH, json.dumps(body), {"Content-Type": "application/json"})
        time.sleep(seconds)
        connection.close()

    def stop(self, timeout_seconds: float = 30.0) -> str:
        """Stop the process group and return the name of the last signal that the main process needed."""
        needed = "none"
        for stop_signal in (signal.SIGTERM, signal.SIGKILL):
            if self.process.poll() is None:
                needed = stop_signal.name
            try:
                os.killpg(self.process.pid, stop_signal)  # A child can outlive the main process.
            except ProcessLookupError:
                break
            try:
                self.process.wait(timeout_seconds)
            except subprocess.TimeoutExpired:
                continue
        self.process.wait()
        return needed


def server_environment(server: Path, inherited) -> dict[str, str]:
    """Add the CUDA tools of the server environment. The `deep_gemm` package stops without `CUDA_HOME`."""
    cuda_home = next(server.parent.parent.glob("lib/python*/site-packages/nvidia/cu13"))
    path = f"{server.parent}:{cuda_home / 'bin'}:{inherited['PATH']}"
    return {**inherited, "HF_HUB_OFFLINE": "1", "CUDA_HOME": str(cuda_home), "PATH": path}


def token_limit(text: str) -> int:
    return max(MINIMUM_TOKEN_LIMIT, len(text) * MAXIMUM_FRAMES_PER_CHARACTER)


def speech_request(text: str, reference_wav: bytes, transcript: str, seed: int = SEED) -> dict[str, object]:
    return {
        "model": MODEL_NAME,
        "input": text,
        "ref_audio": "data:audio/wav;base64," + base64.b64encode(reference_wav).decode(),
        "ref_text": transcript,
        "response_format": "wav",
        "max_new_tokens": token_limit(text),
        "seed": seed,
        **SAMPLING,
    }


def speech_defect(text: str, content: bytes) -> str | None:
    """Return the reason to reject the speech, or None. The model can stay in silence after a sentence."""
    if wav_seconds(content) * FRAMES_PER_SECOND >= token_limit(text) - 16:
        return "token limit"
    silence = longest_silence_seconds(content)
    return f"{silence} s of silence" if silence > MAXIMUM_SILENCE_SECONDS else None


def measure_passages(passages, speak_chunk, save) -> list[dict[str, object]]:
    """Speak each passage, save its audio, and return the measurements."""
    results = []
    for passage in passages:
        started = time.monotonic()
        parts, first_chunk_seconds = [], 0.0
        for chunk in passage.chunks:
            parts.append(speak_chunk(passage, chunk))
            first_chunk_seconds = first_chunk_seconds or time.monotonic() - started
        elapsed = time.monotonic() - started
        audio_seconds = sum(wav_seconds(part) for part in parts)
        save(passage.name, join_wavs(parts))
        result = {
            "passage": passage.name,
            "chunks": len(parts),
            "audio_seconds": round(audio_seconds, 2),
            "longest_silence_seconds": max(longest_silence_seconds(part) for part in parts),
            "first_chunk_seconds": round(first_chunk_seconds, 2),
            "total_seconds": round(elapsed, 2),
            "real_time_factor": round(elapsed / audio_seconds, 3),
        }
        logging.info("%s", json.dumps(result))
        results.append(result)
    return results


def references(output: Path) -> dict[str, tuple[bytes, str]]:
    return {
        language: ((output / "reference" / f"{language}.wav").read_bytes(), reference_text(language))
        for language in ("en", "fr", "es", "ru")
    }


def write_results(output: Path, name: str, results: dict[str, object]) -> None:
    (output / f"{name}.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def audio_writer(output: Path, engine: str):
    directory = output / engine
    directory.mkdir(parents=True, exist_ok=True)
    return lambda name, content: (directory / f"{name}.wav").write_bytes(content)


def require_free_memory(maximum_used_mib: int, read=used_gpu_memory_mib) -> int:
    """Return the used memory. Stop when a different service needs the GPU now."""
    used = read()
    if used > maximum_used_mib:
        raise SystemExit(f"The GPU already has {used} MiB in use. The limit for this test is {maximum_used_mib} MiB.")
    return used


def run_reference(arguments: argparse.Namespace) -> None:
    import numpy as np

    from dictator.synthesis.config import SynthesisConfig
    from dictator.synthesis.pocket.backend import PocketTTSBackend

    require_free_memory(arguments.maximum_used_mib)
    config = SynthesisConfig.from_env()
    narrator = PocketTTSBackend(model_root=config.pocket_tts_model_root, max_workers=1)
    save = audio_writer(arguments.output, "reference")
    for language in ("en", "fr", "es", "ru"):
        samples = np.clip(narrator.speak(language, reference_text(language)), -1.0, 1.0)
        save(language, encode_wav((samples * 32767).astype("<i2").tobytes()))


def run_higgs(arguments: argparse.Namespace) -> None:
    before = require_free_memory(arguments.maximum_used_mib)
    clips = references(arguments.output)
    command = [
        str(arguments.server), "serve", "--model-path", str(arguments.model), "--model-name", MODEL_NAME,
        "--host", HOST, "--port", str(arguments.port), *arguments.server_option,
    ]  # fmt: skip
    environment = server_environment(arguments.server, os.environ)
    results: dict[str, object] = {"command": command, "used_mib_before": before}

    save = audio_writer(arguments.output, "higgs")
    rejected: list[dict[str, object]] = []

    def request(passage: Passage, chunk: str, seed: int = SEED) -> dict[str, object]:
        return speech_request(chunk, *clips[passage.reference_language], seed)

    def speak_chunk(passage: Passage, chunk: str) -> bytes:
        for seed in range(SEED, SEED + SPEECH_ATTEMPTS):
            content = server.speak(request(passage, chunk, seed))
            defect = speech_defect(chunk, content)
            if defect is None:
                return content
            rejected.append({"passage": passage.name, "characters": len(chunk), "seed": seed, "defect": defect})
            (arguments.output / f"rejected-{passage.name}-{len(chunk)}-{seed}.wav").write_bytes(content)
        raise RuntimeError(f"{passage.name}: {SPEECH_ATTEMPTS} seeds gave a defect for {len(chunk)} characters")

    server = HiggsServer(command, arguments.port, arguments.output / "higgs-server.log", environment)
    try:
        with PeakMemory(used_gpu_memory_mib) as peak:
            results["start_seconds"] = round(server.wait_until_ready(arguments.start_timeout), 1)
            results["used_mib_ready"] = used_gpu_memory_mib()
            passages = comparison_passages(arguments.chunk_characters)
            results["rejected"] = rejected
            results["passages"] = measure_passages(passages, speak_chunk, save)
            english = next(passage for passage in passages if passage.name == "en-short")

            probe = " ".join(long_text("en").split())
            results["length_probe"] = []
            for limit in LENGTH_PROBE_CHARACTERS:
                text = pack_sentences(probe, limit)[0]
                seconds, defects = [], []
                for seed in range(LENGTH_PROBE_SEEDS):
                    content = server.speak(request(english, text, seed))
                    save(f"probe-{limit}-{seed}", content)
                    seconds.append(round(wav_seconds(content), 2))
                    defects.append(speech_defect(text, content))
                entry = {"characters": len(text), "text": text, "audio_seconds": seconds, "defects": defects}
                logging.info("%s", json.dumps(entry))
                results["length_probe"].append(entry)

            server.cancel_after(request(english, pack_sentences(probe, 1200)[0]), 1.0)
            started = time.monotonic()
            server.speak(request(english, english.text))
            results["seconds_for_request_after_cancel"] = round(time.monotonic() - started, 2)

            soak_chunks = pack_sentences(probe, 200)
            soak_seconds, failures = [], []
            for index in range(arguments.soak):
                started = time.monotonic()
                chunk = soak_chunks[index % len(soak_chunks)]
                try:
                    defect = speech_defect(chunk, server.speak(request(english, chunk, index)))
                    if defect is not None:
                        failures.append(f"{index}: {defect} for {len(chunk)} characters")
                except (OSError, RuntimeError, ValueError) as error:
                    failures.append(f"{index}: {error}")
                soak_seconds.append(time.monotonic() - started)
            results["soak"] = {
                "requests": arguments.soak, "failures": failures,
                "median_seconds": round(sorted(soak_seconds)[len(soak_seconds) // 2], 2),
                "maximum_seconds": round(max(soak_seconds), 2), "used_mib_after": used_gpu_memory_mib(),
            }  # fmt: skip
        results["used_mib_peak"] = peak.mib
    finally:
        started = time.monotonic()
        results["stop_signal"] = server.stop()
        released = wait_for_memory(before + 64, 60.0)
        results["stop_seconds"] = None if released is None else round(time.monotonic() - started, 1)
        results["used_mib_after_stop"] = used_gpu_memory_mib()
        write_results(arguments.output, "higgs", results)


def run_score(arguments: argparse.Namespace) -> None:
    import whisper

    require_free_memory(arguments.maximum_used_mib)
    recognizer = whisper.load_model(arguments.whisper_model, download_root=str(arguments.whisper_cache))
    expected = {passage.name: (passage.language, passage.text) for passage in comparison_passages(400)}
    probes = json.loads((arguments.output / "higgs.json").read_text(encoding="utf-8")).get("length_probe", [])
    for limit, probe in zip(LENGTH_PROBE_CHARACTERS, probes):
        for seed in range(LENGTH_PROBE_SEEDS):
            expected[f"probe-{limit}-{seed}"] = ("en", probe["text"])
    scores = []
    for engine in ("higgs", "qwen3"):
        for path in sorted((arguments.output / engine).glob("*.wav")):
            language, text = expected[path.stem]
            heard = recognizer.transcribe(str(path), language=language, condition_on_previous_text=False)["text"]
            score = {"engine": engine, "passage": path.stem, "word_error_rate": round(word_error_rate(text, heard), 4)}
            logging.info("%s", json.dumps(score))
            scores.append({**score, "heard": heard.strip()})
    write_results(arguments.output, "scores", {"whisper_model": arguments.whisper_model, "scores": scores})


STEPS = {"reference": run_reference, "higgs": run_higgs, "score": run_score}


def parse_arguments(values: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--maximum-used-mib", type=int, default=4096, help="Used GPU memory that prevents a test.")
    parser.add_argument("--server", type=Path, default=Path("/work/higgs-venv/bin/sgl-omni"))
    parser.add_argument("--model", type=Path, default=Path("/work/higgs-model"))
    parser.add_argument("--server-option", action="append", default=[], help="One more `sgl-omni serve` argument.")
    parser.add_argument("--port", type=int, default=18741)
    parser.add_argument("--start-timeout", type=float, default=900.0)
    parser.add_argument("--chunk-characters", type=int, default=400)
    parser.add_argument("--soak", type=int, default=100)
    parser.add_argument("--whisper-model", default="medium")
    parser.add_argument("--whisper-cache", type=Path, default=Path("/home/app/.cache/whisper"))
    return parser.parse_args(values)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s", datefmt="%H:%M:%S")
    arguments = parse_arguments()
    arguments.output.mkdir(parents=True, exist_ok=True)
    STEPS[arguments.step](arguments)


if __name__ == "__main__":
    main()
