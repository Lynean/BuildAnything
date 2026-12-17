"""Exercise the standalone skill helper through real subprocess invocations.

These tests check project and verification behavior without a model or app server.
They do not evaluate AI design quality or claim hardware validation.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[1] / "buildanything/scripts/project.py"


class SkillProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project with spaces"

    def run_helper(self, action, *args, success=True):
        result = subprocess.run([sys.executable, str(HELPER), action, "--root", str(self.root), *args],
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def init(self):
        return self.run_helper("init", "--name", "Lamp", "--aim", "Detect two claps")

    def test_resume_preserves_records_and_reinit_refuses(self):
        self.init()
        artifact = self.root / "design.md"
        artifact.write_text("Design evidence", encoding="utf-8")
        self.run_helper("log", "--kind", "deliverable", "--summary", "Design", "--files", "design.md")
        before = (self.root / ".buildanything/events.jsonl").read_bytes()
        self.run_helper("init", "--name", "Other", "--aim", "Different", success=False)
        self.assertEqual((self.root / ".buildanything/events.jsonl").read_bytes(), before)
        context = self.run_helper("context")
        self.assertEqual(context["aim"], "Detect two claps")
        self.assertEqual(context["recent"][-1]["data"]["files"], ["design.md"])

    def test_pause_blocks_logs_and_command_execution_but_not_context(self):
        self.init()
        path = self.root / ".buildanything/project.json"
        metadata = json.loads(path.read_text())
        metadata["paused"] = True
        path.write_text(json.dumps(metadata))
        self.assertTrue(self.run_helper("context")["paused"])
        self.run_helper("log", "--kind", "step", "--summary", "blocked", success=False)
        self.run_helper("verify", "--title", "blocked", "--", sys.executable, "-c",
                        "from pathlib import Path; Path('unexpected').touch()", success=False)
        self.assertFalse((self.root / "unexpected").exists())

    def test_legacy_project_is_not_initialized(self):
        ledger = self.root / "ledger"
        ledger.mkdir(parents=True)
        (ledger / "events.jsonl").write_text("{}\n")
        self.run_helper("init", "--name", "Legacy", "--aim", "Preserve", success=False)
        self.assertFalse((self.root / ".buildanything").exists())

    def test_verification_records_success_failure_and_output(self):
        self.init()
        result = self.run_helper("verify", "--title", "pass", "--", sys.executable, "-c", "print('real output')")
        self.assertEqual(result["status"], "passed")
        self.assertIn("real output", (self.root / result["log"]).read_text())
        failed = self.run_helper("verify", "--title", "fail", "--", sys.executable, "-c", "raise SystemExit(7)", success=False)
        self.assertEqual(json.loads(failed.stdout)["exit_code"], 7)
        self.assertEqual(self.run_helper("context")["recent"][-1]["data"]["status"], "failed")

    def test_timeout_and_missing_executable_record_failure(self):
        self.init()
        result = self.run_helper("verify", "--title", "timeout", "--timeout", "1", "--",
                                 sys.executable, "-c", "import time; time.sleep(20)", success=False)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(json.loads(result.stdout)["status"], "timeout")
        result = self.run_helper("verify", "--title", "missing", "--", "nonexistent-buildanything-command", success=False)
        self.assertEqual(json.loads(result.stdout)["status"], "failed")

    def test_artifact_and_cwd_cannot_escape_root(self):
        self.init()
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("outside")
        self.run_helper("log", "--kind", "deliverable", "--summary", "escape", "--files", "../outside.txt", success=False)
        self.run_helper("log", "--kind", "deliverable", "--summary", "missing", "--files", "missing.txt", success=False)
        self.run_helper("verify", "--title", "escape", "--cwd", "..", "--", sys.executable, "-c", "print('bad')", success=False)
        self.assertEqual(len(self.run_helper("context")["recent"]), 1)


if __name__ == "__main__":
    unittest.main()
