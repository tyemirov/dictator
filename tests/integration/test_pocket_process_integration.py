"""The Pocket TTS backend with real model processes."""

import multiprocessing
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest.mock import MagicMock

from dictator.runtime import DependencyError
from dictator.synthesis.pocket import backend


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


if __name__ == "__main__":
    unittest.main()
