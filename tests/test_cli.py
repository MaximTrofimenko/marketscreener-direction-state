import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def run_cli(self,*arguments):
        return subprocess.run([sys.executable,str(ROOT/"scripts/project.py"),*map(str,arguments)],cwd=ROOT,text=True,capture_output=True)

    def test_request_uses_explicit_replay_clock(self):
        result=self.run_cli("validate","request",ROOT/"fixtures/contracts/ready-request.json","--now","2026-10-17T12:01:00Z")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('"inference_allowed": true',result.stdout)

    def test_fixture_suite_writes_report_and_refuses_accidental_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments=["evaluate","--labels",ROOT/"fixtures/contracts/labels.csv","--predictions",ROOT/"fixtures/contracts/model.csv",
                       "--majority",ROOT/"fixtures/contracts/majority.csv","--rules",ROOT/"fixtures/contracts/rules.csv",
                       "--run-kind","fixture_smoke","--output",directory]
            first=self.run_cli(*arguments)
            self.assertEqual(first.returncode,0,first.stderr)
            self.assertTrue((Path(directory)/"evaluation.json").is_file())
            self.assertIn("искусственных",(Path(directory)/"evaluation.md").read_text(encoding="utf-8"))
            self.assertEqual(self.run_cli(*arguments).returncode,2)

    def test_final_holdout_requires_release_before_reading_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            result=self.run_cli("evaluate","--labels","missing.csv","--predictions","missing.csv","--split","test","--output",directory)
            self.assertEqual(result.returncode,2)
            self.assertIn("Test requires",result.stderr)
            self.assertFalse((Path(directory)/"evaluation.json").exists())
