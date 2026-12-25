"""The Pocket TTS backend with real model processes."""

import multiprocessing
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from dictator.runtime import DependencyError
from dictator.synthesis.pocket import backend


def ignore_termination(ready) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    ready.set()
    time.sleep(30)


class PocketProcessIntegrationTests(unittest.TestCase):
    def test_a_real_model_process_reports_that_it_cannot_load(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(DependencyError, "'en' did not load: .*(No such file|not exist|not found)"):
                backend.PocketTTSWorker("en", Path(directory))

    def test_a_closed_model_process_stops(self):
        process = backend.PocketTTSWorker.__new__(backend.PocketTTSWorker)
        process._connection = MagicMock()
        process._process = multiprocessing.get_context("spawn").Process(target=time.sleep, args=(5,), daemon=True)
        process._process.start()
        self.assertTrue(process.alive)
        process.close()
        self.assertFalse(process.alive)
        self.assertEqual(process._process.exitcode, -signal.SIGTERM)

    def test_a_model_process_that_ignores_the_termination_is_killed(self):
        context = multiprocessing.get_context("spawn")
        ready = context.Event()
        process = backend.PocketTTSWorker.__new__(backend.PocketTTSWorker)
        process._connection = MagicMock()
        process._process = context.Process(target=ignore_termination, args=(ready,), daemon=True)
        process._process.start()
        self.assertTrue(ready.wait(20))
        with patch.object(backend, "STOP_TIMEOUT_SECONDS", 0.2):
            process.close()
        self.assertEqual(process._process.exitcode, -signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
