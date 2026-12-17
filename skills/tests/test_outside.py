"""Checks the outside-expert script without calling any expert: coverage of cases, a missing tool, and that each
expert's saved session is deleted once its answer is safe (and kept when it failed)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "buildanything" / "scripts" / "outside.py"
CASES = "# Situations\n\n## C01 First\n- Steps: x\n\n## C02 Second\n- Steps: y\n\n## C03 Third\n- Steps: z\n"


class Outside(unittest.TestCase):
    def run_in(self, tmp, *args, env=None):
        done = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, **(env or {})}, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def folder(self, tests, plan=""):
        tmp = tempfile.mkdtemp()
        Path(tmp, "CASES.md").write_text(CASES, encoding="utf-8")
        Path(tmp, "PLAN.md").write_text(plan, encoding="utf-8")
        Path(tmp, "test_it.py").write_text("import unittest\nclass T(unittest.TestCase):\n" + tests, encoding="utf-8")
        return tmp

    def covered(self, tmp):
        return self.run_in(tmp, "covered", "--cases", "CASES.md", "--plan", "PLAN.md", "--tests", "test_it.py", "--",
                           sys.executable, "-m", "unittest", "-v", "test_it")

    def test_every_case_needs_a_passing_test_or_a_reason(self):
        good = "    def test_C01_a(self): pass\n    def test_C02_b(self): pass\n"
        code, said = self.covered(self.folder(good, "- C03 no test: covered by the person checking the print"))
        self.assertEqual(code, 0, said)
        code, said = self.covered(self.folder(good, "C03 is hard"))
        self.assertEqual(code, 1, said)
        self.assertIn("Not covered: C03", said)

    def test_a_failing_test_does_not_count(self):
        tests = "    def test_C01_a(self): pass\n    def test_C02_b(self): pass\n    def test_C03_c(self): self.fail('wrong')\n"
        code, said = self.covered(self.folder(tests))
        self.assertEqual(code, 1, said)
        self.assertIn("The tests fail", said)

    def test_an_id_only_in_a_comment_needs_the_test_to_be_named(self):
        tests = "    # C01 C02 C03\n    def test_a(self): pass\n"
        code, said = self.covered(self.folder(tests))
        self.assertEqual(code, 1, said)
        self.assertIn("Not covered: C01, C02, C03", said)

    def test_a_missing_tool_is_not_a_clean_result(self):
        tmp = self.folder("    def test_a(self): pass\n")
        Path(tmp, "REQUEST.md").write_text("Make a thing.", encoding="utf-8")
        code, said = self.run_in(tmp, "review", "--request", "REQUEST.md", "--files", "PLAN.md",
                                 env={"BUILDANYTHING_NITPICKER": "no-such-tool-here:x"})
        self.assertEqual(code, 2, said)
        self.assertIn("Not checked", said)
        self.assertTrue(Path(tmp, "REVIEW.brief.txt").exists())
        self.assertFalse(Path(tmp, "REVIEW.md").exists())



class Sessions(unittest.TestCase):
    """Stands in for codex and agy and records what the script asks them to do."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("outside_under_test", SCRIPT)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.calls, self.fail = [], False
        from unittest import mock
        for name, value in (("shutil.which", lambda tool: "C:/fake/" + tool), ("subprocess.run", self.fake)):
            patcher = mock.patch(name, value)  # shared modules: undone after each test so other tests run for real
            patcher.start()
            self.addCleanup(patcher.stop)
        self.out = Path(tempfile.mkdtemp(), "ANSWER.md")
        os.environ.pop("BUILDANYTHING_KEEP_SESSIONS", None)

    def fake(self, cmd, **_):
        self.calls.append(cmd)
        if self.fail and ("exec" in cmd or "-p" in cmd):
            return subprocess.CompletedProcess(cmd, 1, "", "quota reached")
        if cmd[1] == "exec":
            Path(cmd[cmd.index("-o") + 1]).write_text("1. A fault", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, '{"type":"thread.started","thread_id":"11111111-2222-3333-4444-555555555555"}\n', "")
        if cmd[1] == "-p":
            said = {"conversation_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "status": "SUCCESS", "response": "## C01 A case"}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(said), "")
        return subprocess.CompletedProcess(cmd, 0, "Deleted", "")

    def test_codex_session_is_deleted_after_the_answer_is_saved(self):
        self.assertEqual(self.mod.ask("codex:m", "prompt", [], self.out), 0)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "1. A fault")
        self.assertEqual(self.calls[-1], ["codex", "delete", "--force", "11111111-2222-3333-4444-555555555555"])

    def test_antigravity_session_is_deleted_and_only_the_answer_kept(self):
        self.assertEqual(self.mod.ask("agy:m", "prompt", [], self.out), 0)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "## C01 A case")
        self.assertEqual(self.calls[-1], ["agy", "conversations", "clean", "--yes", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"])

    def test_a_failed_expert_keeps_its_session(self):
        self.fail = True
        self.assertEqual(self.mod.ask("codex:m", "prompt", [], self.out), 1)
        self.assertEqual(len(self.calls), 1)

    def test_sessions_can_be_kept_on_request(self):
        os.environ["BUILDANYTHING_KEEP_SESSIONS"] = "1"
        try:
            self.assertEqual(self.mod.ask("agy:m", "prompt", [], self.out), 0)
        finally:
            os.environ.pop("BUILDANYTHING_KEEP_SESSIONS")
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
