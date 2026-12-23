#!/usr/bin/env python3
"""Render the Pocket TTS acceptance passages through a local Dictator gRPC server.

Run it in the Linux image with network access off. It writes one WAV file for
each language and prints the measurements as JSON lines.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import grpc  # noqa: E402
import psutil  # noqa: E402

from dictator.client import SynthesisClient  # noqa: E402
from dictator.speech.v1 import voice_pb2  # noqa: E402
from dictator.synthesis.pocket import LANGUAGES  # noqa: E402
from dictator.transport.grpc.config import ServerConfig  # noqa: E402
from dictator.transport.grpc.server import build_server  # noqa: E402

TOKEN = "acceptance"


def memory_mb() -> int:
    """Return the resident memory of this process and its model processes."""
    own = psutil.Process()
    return sum(process.memory_info().rss for process in (own, *own.children())) // 2**20


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--languages", nargs="+", default=LANGUAGES, choices=LANGUAGES)
    parser.add_argument("--long", action="store_true", help="Render ten minutes for each language.")
    parser.add_argument("--concurrent", action="store_true", help="Render all languages at the same time.")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    passages = json.loads((ROOT / "tests" / "pocket_tts_passages.json").read_text(encoding="utf-8"))
    print(json.dumps({"host": platform.platform(), "cpus": os.cpu_count(), "python": platform.python_version()}))

    with tempfile.TemporaryDirectory() as artifacts:
        server = build_server(
            ServerConfig(
                artifact_root=Path(artifacts), auth_token=TOKEN, max_workers=12, max_inflight=8, synthesis_job_workers=4
            )
        )
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        client = SynthesisClient(grpc.insecure_channel(f"127.0.0.1:{port}"), metadata=(("x-dictator-token", TOKEN),))

        def render(language: str) -> dict[str, object]:
            text = (
                (ROOT / "tests" / "pocket_tts_long" / f"{language}.txt").read_text(encoding="utf-8")
                if args.long
                else "\n\n".join(passages[language]["paragraphs"])
            )
            started = time.monotonic()
            job = client.submit_synthesize_job(
                text=text,
                language_code=language,
                synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS,
                include_timeline=True,
            )
            first_chunk = None
            while (state := client.get_synthesis_job(job.job_id)).result is None:
                if state.error_message:
                    raise RuntimeError(state.error_message)
                if first_chunk is None and state.completed_chunks:
                    first_chunk = time.monotonic() - started
                time.sleep(0.05)
            total = time.monotonic() - started
            source = next((Path(artifacts) / state.result.audio_artifact_id).glob("*.wav"))
            (args.output / f"{language}.wav").write_bytes(source.read_bytes())
            timeline = next((Path(artifacts) / state.result.timeline_artifact_id).glob("*.timeline.json"))
            (args.output / f"{language}.timeline.json").write_bytes(timeline.read_bytes())
            seconds = state.result.audio_duration_seconds
            return {
                "language": language, "chunks": state.result.chunk_count, "audio_seconds": round(seconds, 2),
                "first_chunk_seconds": round(first_chunk or total, 2), "total_seconds": round(total, 2),
                "ratio": round(seconds / total, 2),
            }  # fmt: skip

        peak = [0]
        done = threading.Event()

        def watch_memory() -> None:
            while not done.wait(0.5):
                peak[0] = max(peak[0], memory_mb())

        watcher = threading.Thread(target=watch_memory, daemon=True)
        watcher.start()
        started = time.monotonic()
        with ThreadPoolExecutor(len(args.languages) if args.concurrent else 1) as executor:
            results = list(executor.map(render, args.languages))
        wall = time.monotonic() - started
        done.set()
        watcher.join()
        if not peak[0]:
            raise RuntimeError("the memory measurement failed")
        for result in results:
            print(json.dumps(result))
        audio = sum(result["audio_seconds"] for result in results)
        print(json.dumps({"concurrent": args.concurrent, "ratio": round(audio / wall, 2), "peak_memory_mb": peak[0]}))
        server.stop(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
