from pathlib import Path
import re
import unittest

import yaml


class SuiteContractTests(unittest.TestCase):
    repository_root = Path(__file__).resolve().parents[1]

    def make_rule(self, target: str) -> str:
        """Return the prerequisites and recipe of one Makefile target."""
        makefile = (self.repository_root / "Makefile").read_text(encoding="utf-8")
        rule = re.search(rf"^{re.escape(target)}:(.*\n(?:\t.*\n)*)", makefile, re.MULTILINE)
        self.assertIsNotNone(rule, target)
        return rule.group(1)

    def test_unit_discovery_excludes_the_integration_suite(self) -> None:
        # unittest discovery enters a subdirectory only when it is a package.
        integration_root = self.repository_root / "tests" / "integration"
        self.assertTrue(list(integration_root.glob("test_*.py")))
        self.assertFalse((integration_root / "__init__.py").exists())
        self.assertEqual(list((self.repository_root / "tests").glob("test_*_integration.py")), [])
        self.assertNotIn("integration", self.make_rule("test"))

    def test_full_ci_runs_both_suites_with_the_coverage_threshold(self) -> None:
        self.assertEqual(self.make_rule("ci").split(), ["proto-check", "coverage"])
        coverage_rule = self.make_rule("coverage")
        self.assertRegex(coverage_rule, r"\$\(MAKE\) test TEST_PATTERN='test_\*\.py' ")
        self.assertRegex(coverage_rule, r"\$\(MAKE\) test-integration INTEGRATION_TESTS= ")
        self.assertIn("coverage report", coverage_rule)

    def test_github_actions_runs_only_the_unit_suite(self) -> None:
        commands = []
        for workflow_path in (self.repository_root / ".github" / "workflows").glob("*.y*ml"):
            workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
            commands += [step["run"] for job in workflow["jobs"].values() for step in job["steps"] if "run" in step]
        self.assertIn("make test", commands)
        for command in commands:
            self.assertNotRegex(command, r"test-integration|tests/integration|make (?:ci|coverage)")


if __name__ == "__main__":
    unittest.main()
