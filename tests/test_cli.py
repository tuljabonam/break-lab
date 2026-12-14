import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from breaklab.workflows import workflow_report
from test_workflows import page, scenario

ROOT = Path(__file__).resolve().parents[1]


class ReportTests(unittest.TestCase):
    def test_counts_and_redaction(self):
        old = [page(None, ["private-1"], "secret-cursor"),
               page("secret-cursor", ["private-2"], None)]
        new = [page(None, ["private-1"], None)]
        report = workflow_report(scenario(old, new))
        summary = report["scenarios"][0]
        self.assertEqual(summary["old"]["pages"], 2)
        self.assertEqual(summary["new"]["valid_item_occurrences"], 1)
        self.assertEqual(summary["missing_item_occurrences"], 1)
        self.assertTrue(summary["comparison_performed"])
        self.assertNotIn("private-", json.dumps(report))
        self.assertNotIn("secret-cursor", json.dumps(report))

    def test_invalid_capture_skips_membership_comparison(self):
        report = workflow_report(scenario([page(None, [1], "unfinished")], [page(None, [], None)]))
        self.assertFalse(report["scenarios"][0]["comparison_performed"])
        self.assertIsNone(report["scenarios"][0]["missing_item_occurrences"])

    def test_empty_input_not_a_pass(self):
        with self.assertRaises(ValueError):
            workflow_report({"scenarios": []})

    def test_order_setting_must_be_boolean(self):
        chain = [page(None, [1], None)]
        with self.assertRaises(ValueError):
            workflow_report(scenario(chain, chain, order_sensitive="false"))


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "breaklab", *args],
                              capture_output=True, text=True, check=False, timeout=15)

    def test_demo_has_both_controls(self):
        result = self.run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertTrue(output["demo_passed"])
        self.assertEqual(output["clean_control"]["breaking_count"], 0)
        self.assertEqual(output["regression"]["breaking_count"], 1)

    def test_regression_output_and_exit_code(self):
        with tempfile.TemporaryDirectory() as folder:
            report_path = Path(folder) / "report.json"
            result = self.run_cli("workflow-diff", str(ROOT / "examples/workflow_scenarios.json"),
                                  "--output", str(report_path))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(json.loads(result.stdout), json.loads(report_path.read_text()))

    def test_invalid_input_exit_code(self):
        result = self.run_cli("workflow-diff", "does-not-exist.json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("breaklab error", result.stderr)
