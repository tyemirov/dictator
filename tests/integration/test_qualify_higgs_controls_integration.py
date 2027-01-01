"""Run P003 locally through the CLI with simulated recordings and ratings."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_qualify_higgs_controls import simulate_recordings, simulate_votes, table, write_table


class ControlPanelCommandTests(unittest.TestCase):
    def test_simulated_ballots_through_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            corpus, panel = Path(temporary) / "corpus", Path(temporary) / "panel"

            def invoke(action: str, expected: int) -> str:
                arguments = ["--evidence", "simulation"] if action == "plan" else [str(panel)]
                process = subprocess.run(
                    [sys.executable, "-m", "scripts.qualify_higgs_controls", action, str(corpus), *arguments],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(process.returncode, expected, process.stderr)
                return process.stdout

            invoke("plan", 0)
            simulate_recordings(corpus)
            invoke("prepare", 0)
            self.assertEqual(invoke("score", 2), "")
            simulate_votes(panel)
            passed = json.loads(invoke("score", 0))
            self.assertEqual(passed["evidence"], "simulation")
            self.assertTrue(passed["passed"])
            for path in panel.glob("*/ratings.csv"):
                rows = table(path)
                for row in rows:
                    row["preference"] = "tie"
                write_table(path, rows)
            failed = json.loads(invoke("score", 1))
            self.assertFalse(failed["passed"])
            self.assertEqual(sum(failed["successes"].values()), 0)
