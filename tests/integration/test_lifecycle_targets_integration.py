"""The Makefile lifecycle targets with a probe in place of the FWD executable."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class LifecycleTargetsIntegrationTests(unittest.TestCase):
    repository_root = Path(__file__).resolve().parents[2]

    def test_lifecycle_targets_invoke_selected_installed_gateway(self):
        with tempfile.TemporaryDirectory(prefix="dictator lifecycle ") as temporary_root:
            workspace_root = Path(temporary_root)
            application_root = workspace_root / "application checkout"
            application_root.mkdir()
            subprocess.run(["git", "init", "--quiet"], cwd=application_root, check=True)
            probe_source = workspace_root / "probe.go"
            probe_executable = workspace_root / "Gateway probe"
            probe_source.write_text(
                'package main\n'
                'import ("encoding/json"; "os"; "strconv")\n'
                'func main() {\n'
                '  json.NewEncoder(os.Stdout).Encode(os.Args[1:])\n'
                '  status, err := strconv.Atoi(os.Getenv("PROBE_STATUS"))\n'
                '  if err != nil { panic(err) }\n'
                '  os.Exit(status)\n'
                '}\n',
                encoding="utf-8",
            )
            subprocess.run(
                ["go", "build", "-o", str(probe_executable), str(probe_source)],
                cwd=workspace_root, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            for target in ("release", "publish", "deploy"):
                for status in (0, 17):
                    with self.subTest(target=target, status=status):
                        completed = subprocess.run(
                            ["make", "--no-print-directory", "--file",
                             str(self.repository_root / "Makefile"), target,
                             f"FWD_EXECUTABLE={probe_executable}"],
                            cwd=application_root,
                            env={**os.environ, "PROBE_STATUS": str(status)},
                            stdin=subprocess.DEVNULL, check=False, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        )
                        self.assertEqual(completed.returncode == 0, status == 0, completed.stdout)
                        self.assertEqual(
                            json.loads(completed.stdout.splitlines()[0]),
                            [target, "--app-root", str(application_root.resolve())],
                        )
                        if status:
                            self.assertIn("Error 17", completed.stdout)


if __name__ == "__main__":
    unittest.main()
