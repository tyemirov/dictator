from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import generate_grpc_stubs as generator


class SpeechBindingTests(unittest.TestCase):
    def test_check_entrypoint_reads_local_schema_files(self) -> None:
        with (
            patch.object(sys, "argv", ["generate_grpc_stubs.py", "--check"]),
            self.assertRaises(SystemExit) as exit_status,
        ):
            runpy.run_path(generator.__file__, run_name="__main__")
        self.assertEqual(exit_status.exception.code, 0)

    def test_missing_schema_directory_reports_its_path(self) -> None:
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.object(generator, "SOURCE", Path(workspace)),
            self.assertRaisesRegex(SystemExit, f"Missing Speech v1 schema directory: {workspace}/{generator.PACKAGE}"),
        ):
            generator.schema_names()

    def test_empty_schema_tree_is_rejected(self) -> None:
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.object(generator, "SOURCE", Path(workspace)),
            self.assertRaisesRegex(SystemExit, "No Speech v1 schemas"),
        ):
            self.write_schema(Path(workspace), "README.md", b"no schema")
            generator.schema_names()

    def write_schema(self, directory: Path, name: str, source: bytes) -> None:
        package = directory / generator.PACKAGE
        package.mkdir(parents=True)
        (package / name).write_bytes(source)

    def test_check_detects_drift_and_generation_repairs_only_bindings(self) -> None:
        schema = b'syntax = "proto3"; package dictator.speech.v1; message Voice { string name = 1; }'
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.object(generator, "OUTPUT", Path(workspace) / "bindings") as output,
            patch.object(generator, "SOURCE", Path(workspace)),
            patch.object(sys, "argv", ["generate_grpc_stubs.py"]),
        ):
            self.write_schema(Path(workspace), "voice.proto", schema)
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
            patch.object(generator, "SOURCE", Path(workspace)),
            patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "protoc")),
        ):
            self.write_schema(Path(workspace), "voice.proto", b"invalid")
            binding = output / "voice_pb2.py"
            binding.write_text("original")
            with self.assertRaises(subprocess.CalledProcessError):
                generator.main()
            self.assertEqual(binding.read_text(), "original")
