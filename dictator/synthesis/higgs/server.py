"""Lifecycle and HTTP client of one `sgl-omni serve` process group.

The server needs other package versions than Dictator, so it has its own Python
environment. Dictator owns the process, because only its end releases the GPU memory.
"""

from __future__ import annotations

from collections import deque
import http.client
import json
import logging
import os
from pathlib import Path
import signal
import socket
import subprocess
import threading
import time
from typing import Mapping

from dictator.runtime.errors import CanceledError, DependencyError, ProcessingError
from dictator.runtime.termination import add_exit_action, remove_exit_action
from dictator.synthesis.stop import StopCheck, never_stop

from . import MODEL_NAME

HOST = "127.0.0.1"
HEALTH_PATH = "/health"
MODELS_PATH = "/v1/models"
SPEECH_PATH = "/v1/audio/speech"
STATUS_TIMEOUT_SECONDS = 5.0
TRANSFER_TIMEOUT_SECONDS = 30.0
REPLY_TIMEOUT_SECONDS = 300.0
# The first start on a GPU compiles code and took up to 353 seconds in I001.
START_TIMEOUT_SECONDS = 900.0
STOP_TIMEOUT_SECONDS = 10.0
STOP_CHECK_SECONDS = 0.2
START_OUTPUT_LINES = 60


def server_command(executable: Path, model_directory: Path, kv_cache_size: str) -> list[str]:
    """Return the options that I001 qualified, with a KV cache that does not depend on the free GPU memory."""
    return [
        str(executable), "serve",
        "--model-path", str(model_directory),
        "--model-name", MODEL_NAME,
        "--tts_engine.engine.kv_cache_bytes", kv_cache_size,
        "--tts_engine.engine.max_running_requests", "1",
        "--tts_engine.engine.cuda_graph_max_bs", "1",
    ]  # fmt: skip


def server_environment(executable: Path, cache_directory: Path, inherited: Mapping[str, str]) -> dict[str, str]:
    """Add the CUDA tools of the server environment, and keep the compiled GPU code in the cache directory."""
    cuda_home = next(executable.parent.parent.glob("lib/python*/site-packages/nvidia/cu13"), None)
    if cuda_home is None:
        raise DependencyError(
            "dictator.synthesis.higgs_tts3.server_missing",
            f"higgs_tts3 has no CUDA tools in the Python environment of {executable}",
        )
    return {
        **inherited,
        "CUDA_HOME": str(cuda_home),
        "HF_HUB_OFFLINE": "1",
        "HOME": str(cache_directory),
        "PATH": f"{executable.parent}:{cuda_home / 'bin'}:{inherited.get('PATH', os.defpath)}",
        "SGLANG_CACHE_DIR": str(cache_directory / "sglang"),
        "XDG_CACHE_HOME": str(cache_directory / ".cache"),
    }


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]


class HiggsServer:
    """One running model server. The constructor returns when the server accepts requests."""

    def __init__(
        self,
        command: list[str],
        environment: Mapping[str, str],
        should_stop: StopCheck = never_stop,
        *,
        start_timeout_seconds: float = START_TIMEOUT_SECONDS,
    ) -> None:
        self._port = _free_port()
        self._close_lock = threading.RLock()  # A termination signal can interrupt `close` in its own thread.
        self._closed = False
        # The server can write the text of a request, so only the output before the first request is kept.
        self._start_output: deque[str] | None = deque(maxlen=START_OUTPUT_LINES)
        try:
            self._process = subprocess.Popen(
                [*command, "--host", HOST, "--port", str(self._port)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=dict(environment),
                start_new_session=True,
                text=True,
                errors="replace",
            )
        except OSError as exc:
            raise DependencyError(
                "dictator.synthesis.higgs_tts3.server_missing", f"higgs_tts3 server cannot start: {exc}"
            ) from exc
        add_exit_action(self.close)
        threading.Thread(target=self._drain_output, name="dictator-higgs-output", daemon=True).start()
        try:
            self._wait_until_ready(should_stop, time.monotonic() + start_timeout_seconds)
        except BaseException:
            self.close()
            raise
        self._start_output = None

    @property
    def alive(self) -> bool:
        return not self._closed and self._process.poll() is None

    def speak(self, body: Mapping[str, object], should_stop: StopCheck = never_stop) -> bytes:
        """Return the audio file for one request. A stop closes the connection, which cancels the generation."""
        connection = http.client.HTTPConnection(HOST, self._port, timeout=TRANSFER_TIMEOUT_SECONDS)
        try:
            connection.request("POST", SPEECH_PATH, json.dumps(body), {"Content-Type": "application/json"})
            self._wait_for_reply(connection.sock, should_stop)
            response = connection.getresponse()
            content = response.read()
        except (OSError, http.client.HTTPException) as exc:
            self._close_if_unhealthy()
            raise ProcessingError(
                "dictator.synthesis.higgs_tts3.server_stopped",
                f"higgs_tts3 server ended the connection: {type(exc).__name__}",
            ) from exc
        finally:
            connection.close()
        if response.status != http.HTTPStatus.OK:
            self._close_if_unhealthy()
            # The body of the response can contain the text of the user.
            raise ProcessingError(
                "dictator.synthesis.higgs_tts3.generation_failed",
                f"higgs_tts3 server rejected a chunk with HTTP status {response.status}",
            )
        return content

    def close(self) -> None:
        """Stop the server and all its child processes."""
        with self._close_lock:
            if self._closed:
                return
            for stop_signal in (signal.SIGTERM, signal.SIGKILL):
                self._signal_group(stop_signal)
                if self._group_ended(time.monotonic() + STOP_TIMEOUT_SECONDS):
                    break
            else:
                logging.error("higgs_tts3 process group %d did not stop", self._process.pid)
            self._closed = True
        remove_exit_action(self.close)

    def _drain_output(self) -> None:
        with self._process.stdout as output:
            for line in output:
                if (start_output := self._start_output) is not None:
                    start_output.append(line)

    def _wait_until_ready(self, should_stop: StopCheck, deadline: float) -> None:
        while not self._is_ready():
            if should_stop():
                raise CanceledError("dictator.synthesis.canceled", "speech synthesis was canceled")
            exit_code = self._process.poll()
            if exit_code is not None or time.monotonic() > deadline:
                cause = "was not ready in time" if exit_code is None else f"stopped with code {exit_code}"
                logging.error("higgs_tts3 server %s:\n%s", cause, "".join(tuple(self._start_output)))
                raise DependencyError(
                    "dictator.synthesis.higgs_tts3.model_load_failed", f"higgs_tts3 server {cause} during its start"
                )
            time.sleep(STOP_CHECK_SECONDS)

    def _is_ready(self) -> bool:
        if self._get(HEALTH_PATH) is None:
            return False
        models = self._get(MODELS_PATH)
        if models is None:
            return False
        names = [model["id"] for model in json.loads(models)["data"]]
        if names != [MODEL_NAME]:
            raise DependencyError(
                "dictator.synthesis.higgs_tts3.model_load_failed",
                f"higgs_tts3 server has the models {names}, expected {MODEL_NAME!r}",
            )
        return True

    def _get(self, path: str) -> bytes | None:
        """Return the content of a successful response, or None."""
        connection = http.client.HTTPConnection(HOST, self._port, timeout=STATUS_TIMEOUT_SECONDS)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            content = response.read()
        except (OSError, http.client.HTTPException):
            return None
        finally:
            connection.close()
        return content if response.status == http.HTTPStatus.OK else None

    def _wait_for_reply(self, reply: socket.socket, should_stop: StopCheck) -> None:
        deadline = time.monotonic() + REPLY_TIMEOUT_SECONDS
        reply.settimeout(STOP_CHECK_SECONDS)
        while True:
            try:
                reply.recv(1, socket.MSG_PEEK)
                reply.settimeout(TRANSFER_TIMEOUT_SECONDS)
                return
            except TimeoutError:
                pass
            if should_stop():
                raise CanceledError("dictator.synthesis.canceled", "speech synthesis was canceled")
            if time.monotonic() > deadline:
                logging.error("higgs_tts3 server did not answer in %.0f s and stops", REPLY_TIMEOUT_SECONDS)
                self.close()
                raise ProcessingError(
                    "dictator.synthesis.higgs_tts3.generation_failed", "higgs_tts3 server did not answer in time"
                )

    def _close_if_unhealthy(self) -> None:
        """Stop a server whose model process ended, so that the next request starts a new one."""
        if self._get(HEALTH_PATH) is None:
            logging.error("higgs_tts3 server is not healthy and stops, exit code %s", self._process.poll())
            self.close()

    def _signal_group(self, number: int) -> bool:
        """Send a signal to the process group. False means that the group has no running process."""
        try:
            os.killpg(self._process.pid, number)
        except (ProcessLookupError, PermissionError):  # macOS refuses a signal to a group of ended processes.
            return False
        return True

    def _group_ended(self, deadline: float) -> bool:
        while True:
            self._process.poll()
            self._reap_children()
            if not self._signal_group(0):
                self._process.wait()
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)

    def _reap_children(self) -> None:
        """Reap ended children of the server. In the container, Dictator is process 1 and inherits them."""
        try:
            while os.waitpid(-self._process.pid, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass
