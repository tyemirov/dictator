"""A controlled model server with the command line and HTTP interface of `sgl-omni serve`."""

from __future__ import annotations

import http.server
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import wave


def tone_wav(seconds: float, *, silence_seconds: float = 0.0, sample_rate: int = 24_000) -> bytes:
    """Return a mono 16-bit WAV file with a tone and then silence."""
    period = b"".join(
        int(8000 * math.sin(2 * math.pi * index / 100)).to_bytes(2, "little", signed=True) for index in range(100)
    )
    frames = period * int(seconds * sample_rate / 100) + bytes(2 * int(silence_seconds * sample_rate))
    output = io.BytesIO()
    with wave.open(output, "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(2)
        recording.setframerate(sample_rate)
        recording.writeframes(frames)
    return output.getvalue()


def set_behavior(root: Path, **behavior) -> None:
    (root / "behavior.json").write_text(json.dumps(behavior), encoding="utf-8")


def controlled_command(root: Path, command: list[str]) -> list[str]:
    """Replace the server program of a command with this module."""
    return [sys.executable, __file__, str(root), *command[1:]]


def recorded(root: Path, name: str) -> list:
    """Return the entries that the server wrote to one of its records."""
    path = root / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class _Handler(http.server.BaseHTTPRequestHandler):
    root: Path
    model_name: str

    def _behavior(self) -> dict:
        return json.loads((self.root / "behavior.json").read_text(encoding="utf-8"))

    def _record(self, name: str, entry: object) -> None:
        with (self.root / f"{name}.jsonl").open("a", encoding="utf-8") as record:
            record.write(json.dumps(entry) + "\n")

    def _reply(self, status: int, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        behavior = self._behavior()
        if self.path == "/health":
            self._reply(200 if behavior.get("healthy", True) else 503, b"{}")
        else:
            name = behavior.get("model_name", self.model_name)
            self._reply(behavior.get("models_status", 200), json.dumps({"data": [{"id": name}]}).encode())

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        behavior = self._behavior()
        self._record("requests", body)
        print(body["input"], flush=True)
        if behavior.get("exit"):
            os._exit(1)
        if behavior.get("wait"):
            self.connection.settimeout(20)
            self._record("disconnects", self.connection.recv(1) == b"")
            return
        seconds, silence = behavior.get("speech", {}).get(str(body["seed"]), (len(body["input"]) / 15, 0.0))
        content = b"not audio" if behavior.get("damaged") else tone_wav(
            seconds, silence_seconds=silence, sample_rate=behavior.get("sample_rate", 24_000)
        )
        self._reply(behavior.get("status", 200), content)

    def log_message(self, *arguments) -> None:
        pass


def main() -> None:
    root, options = Path(sys.argv[1]), sys.argv[2:]
    _Handler.root = root
    _Handler.model_name = options[options.index("--model-name") + 1]
    behavior = json.loads((root / "behavior.json").read_text(encoding="utf-8"))
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with (root / "starts.jsonl").open("a", encoding="utf-8") as record:
        record.write(json.dumps({"options": options, "child": child.pid, "home": os.environ["HOME"]}) + "\n")
    print("loading the model", flush=True)
    if "start_exit" in behavior:
        sys.exit(behavior["start_exit"])
    time.sleep(behavior.get("start_seconds", 0))
    port = int(options[options.index("--port") + 1])
    http.server.ThreadingHTTPServer(("127.0.0.1", port), _Handler).serve_forever()


if __name__ == "__main__":
    main()
