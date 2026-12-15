from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import generate_grpc_stubs as generator


class SpeechBindingTests(unittest.TestCase):
    def test_missing_schema_commit_reports_the_fetch_command(self) -> None:
        with (
            patch.object(sys, "argv", ["generate_grpc_stubs.py", "--check"]),
            patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "git")),
            self.assertRaisesRegex(SystemExit, f"git fetch origin {generator.SCHEMA_COMMIT}"),
        ):
            runpy.run_path(generator.__file__, run_name="__main__")

    def test_empty_schema_tree_is_rejected(self) -> None:
        with (
            patch.object(sys, "argv", ["generate_grpc_stubs.py"]),
            patch("subprocess.check_output", return_value=b"README.md\n"),
            self.assertRaisesRegex(SystemExit, "No Speech v1 schemas"),
        ):
            generator.main()

    def test_check_detects_drift_and_generation_repairs_only_bindings(self) -> None:
        schema = b'syntax = "proto3"; package dictator.speech.v1; message Voice { string name = 1; }'
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.object(generator, "OUTPUT", Path(workspace) / "bindings") as output,
            patch("subprocess.check_output", side_effect=[b"voice.proto\n", schema] * 4),
            patch.object(sys, "argv", ["generate_grpc_stubs.py"]),
        ):
            self.assertEqual(generator.main(), 0)
            expected = {path.name: path.read_bytes() for path in output.iterdir()}
            self.assertEqual(set(expected), {"voice_pb2.py", "voice_pb2_grpc.py"})
            (output / "voice_pb2.py").write_text("changed")
            (output / "voice_pb2_grpc.py").unlink()
            (output / "obsolete_pb2.py").write_text("stale")
            (output / "__init__.py").write_text("package")
            with (
                patch.object(sys, "argv", ["generate_grpc_stubs.py", "--check"]),
                self.assertRaisesRegex(SystemExit, "obsolete_pb2.py, voice_pb2.py, voice_pb2_grpc.py"),
            ):
                generator.main()
            self.assertEqual((output / "voice_pb2.py").read_text(), "changed")
            self.assertFalse((output / "voice_pb2_grpc.py").exists())
            self.assertTrue((output / "obsolete_pb2.py").exists())

            self.assertEqual(generator.main(), 0)
            self.assertEqual(
                {path.name: path.read_bytes() for path in output.iterdir()},
                {**expected, "__init__.py": b"package"},
            )
            with patch.object(sys, "argv", ["generate_grpc_stubs.py", "--check"]):
                self.assertEqual(generator.main(), 0)

    def test_compiler_failure_preserves_existing_bindings(self) -> None:
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.object(generator, "OUTPUT", Path(workspace)) as output,
            patch.object(sys, "argv", ["generate_grpc_stubs.py"]),
            patch("subprocess.check_output", side_effect=[b"voice.proto\n", b"invalid"]),
            patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "protoc")),
        ):
            binding = output / "voice_pb2.py"
            binding.write_text("original")
            with self.assertRaises(subprocess.CalledProcessError):
                generator.main()
            self.assertEqual(binding.read_text(), "original")
