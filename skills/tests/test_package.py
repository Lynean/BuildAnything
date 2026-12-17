"""The packaged skill works on plain Python, away from this repository, from an idea to proven and back to test again."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package  # noqa: E402

PLAN = {"requirements": [{"key": "R1", "text": "Two claps toggle the lamp", "verification": "Run it", "added_because": "The main job", "proof_needed": "software"},
                         {"key": "R2", "text": "It works in a real room", "verification": "Clap near it", "added_because": "Real use", "proof_needed": "device"}],
        "tests": [{"covers": ["R1", "R2"], "title": "Claps", "owner": "Software", "procedure": "Run check.py", "pass_if": "exit 0", "stage": "design", "proof": "software"}]}


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.skill = self.home / "skills" / "buildanything"
        package.build(self.skill)

    def run_it(self, *args, params=None, ok=True, skip_installed=True):
        if params is not None:
            (self.home / "p.json").write_text(json.dumps(params), encoding="utf-8")
            args += ("--params", f"@{self.home / 'p.json'}")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BUILDANYTHING", "PYTHONPATH"))}
        # a stand-in for a computer with nothing installed: these libraries refuse to import
        blocked = self.home / "blocked"
        for name in ("pydantic", "fastapi", "pypdf", "httpx", "serial", "pyflakes", "defusedxml", "agents", "openai", "fastmcp", "keyring", "uvicorn"):
            (blocked / name).mkdir(parents=True, exist_ok=True)
            (blocked / name / "__init__.py").write_text(f"raise ModuleNotFoundError('No module named {name}', name='{name}')\n", encoding="utf-8")
        env.update(USERPROFILE=str(self.home), HOME=str(self.home), PYTHONPATH=str(blocked), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(self.skill / "scripts/engine.py"), *args], cwd=self.home, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode == 0, ok, done.stderr + done.stdout[-500:])
        return json.loads(done.stdout) if ok else done.stderr

    def test_idea_to_proven_without_the_repository_or_any_library(self):
        pid = self.run_it("create", "--name", "Lamp", "--aim", "Clap", "--gate-profile", "advisory")["id"]
        root = Path(self.run_it("cobuilder", pid, "context")["rootPath"])
        self.assertIn(self.home.resolve(), root.resolve().parents)  # the person's own folder, not inside the skill
        (root / "check.py").write_text("assert 2 + 2 == 4\n", encoding="utf-8")
        bad = {"tests": [{**PLAN["tests"][0], "stage": "someday"}]}
        self.assertIn("stage", self.run_it("cobuilder", pid, "plan", params=bad, ok=False))
        plan = self.run_it("cobuilder", pid, "plan", params=PLAN)
        self.assertEqual(plan["needsStrongerTest"], {"R2": "device"})
        self.run_it("confirm", pid, "--ids", ",".join(f["id"] for f in plan["filed"]))
        ran = self.run_it("cobuilder", pid, "verify", params={"title": "Claps", "command": [sys.executable, "check.py"], "files": ["check.py"], "mistakes": [{"file": "check.py", "old": "2 + 2", "new": n} for n in ("2 + 3", "2 + 2 + 5", "2 + 2 - 5")]})
        self.assertTrue(self.run_it("tests", pid, "propose_result", params={"test_key": "T1", "outcome": "passed", "evidence": "check.py passed", "evidence_events": [ran["eventId"]]})["recorded"])
        self.assertEqual([r["status"] for r in self.run_it("tests", pid, "summary")["rows"]], ["proven", "partial"])
        self.assertTrue(Path(self.run_it("view", pid, "--no-open")["page"]).is_file())
        (root / "check.py").write_text("print('new')\n", encoding="utf-8")
        self.assertEqual([r["status"] for r in self.run_it("tests", pid, "summary")["rows"]], ["retest", "retest"])
        missing = self.run_it("cobuilder", pid, "verify", params={"title": "Claps", "command": ["no-such-tool"], "files": ["check.py"], "test_key": "T1"})
        self.assertTrue(missing["blocked"])
        self.assertEqual({r["status"] for r in self.run_it("tests", pid, "blocked", params={"test_key": "T1", "reason": "The tool is missing"})["rows"]}, {"blocked"})
        self.assertEqual(self.run_it("tests", pid, "set_proof", params={"key": "R1", "proof_needed": "device"})["rows"][0]["proofNeeded"], "device")
        self.run_it("status", pid)
        self.assertIn("full BuildAnything install", self.run_it("mcp", ok=False))

    def test_reinstalling_removes_only_its_own_old_files(self):
        target = self.home / "installed"
        package.install(target)
        (target / "my-notes.md").write_text("mine", encoding="utf-8")
        stale = target / "engine/buildanything/retired.py"
        stale.write_text("", encoding="utf-8")
        listed = json.loads((target / package.MANIFEST).read_text(encoding="utf-8"))
        (target / package.MANIFEST).write_text(json.dumps([*listed, "engine/buildanything/retired.py", "../outside.txt"]), encoding="utf-8")
        (self.home / "outside.txt").write_text("keep", encoding="utf-8")
        package.install(target)
        self.assertFalse(stale.exists())
        self.assertTrue((target / "my-notes.md").exists() and (self.home / "outside.txt").exists())


if __name__ == "__main__":
    unittest.main()
