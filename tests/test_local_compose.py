from pathlib import Path
import subprocess
import unittest


class LocalComposeTests(unittest.TestCase):
    def test_local_commands_forward_arguments_and_propagate_failures(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        probe = """
            docker() { printf '%s\\0' "$@"; return 17; }
            source "$0" "$@"
        """
        for script, arguments, expected in (
            ("up", [], ["up", "--build", "-d"]),
            ("up", ["--attach", "one value"], ["up", "--build", "--attach", "one value"]),
            ("down", [], ["rm", "-f", "-s"]),
            ("down", ["--stop"], ["rm", "-f", "-s", "--stop"]),
        ):
            with self.subTest(script=script, arguments=arguments):
                result = subprocess.run(
                    ["/bin/bash", "-c", probe, str(repository / "scripts" / f"{script}.sh"), *arguments],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 17, result.stderr)
                self.assertEqual(result.stdout.split("\0"), ["compose", *expected, "dictator", ""])
