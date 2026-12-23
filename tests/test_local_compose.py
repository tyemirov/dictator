from pathlib import Path
import subprocess
import unittest

import yaml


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

    def test_demo_shutdown_removes_declared_compose_services(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        declared_services = yaml.safe_load((repository / "docker-compose.yml").read_text())["services"]
        probe = """
            docker() { printf '%s\\0' "$@"; return 17; }
            source "$0" "$@"
        """
        demo_profile = ["--profile", "voice-clone-demo"]
        demo_services = ["voice-clone-web", "voice-clone-bridge"]
        for arguments, profiles, forwarded_arguments, services in (
            ([], demo_profile, [], demo_services),
            (["--volumes"], demo_profile, ["--volumes"], demo_services),
            (["--with-dictator"], ["--profile", "ghcr-gpu", *demo_profile], [], ["dictator-image", *demo_services]),
        ):
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    ["/bin/bash", "-c", probe, str(repository / "scripts" / "voice-clone-demo-down.sh"), *arguments],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 17, result.stderr)
                self.assertEqual(
                    result.stdout.split("\0"),
                    ["compose", *profiles, "rm", "-f", "-s", *forwarded_arguments, *services, ""],
                )
                self.assertLessEqual(set(services), set(declared_services))
