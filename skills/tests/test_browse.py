"""Checks the page-opening script on small pages that are right or wrong in one way each.

Skipped where Node 22 or a browser is missing; the script says "Not checked" there, and these tests rely on that.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "buildanything" / "scripts" / "browse.mjs"
PAGE = """<meta name=viewport content="width=device-width"><input id=n><button onclick="localStorage.n=n.value;show()">Save</button><p id=p></p>
<script>const show=()=>{p.textContent='Hello '+(localStorage.n||'nobody')};show();%s</script>%s"""


class Browse(unittest.TestCase):
    def run_on(self, script="", extra="", steps=None):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "page.html"
            page.write_text(PAGE % (script, extra), encoding="utf-8")
            more = []
            if steps is not None:
                more = [str(Path(tmp) / "steps.js")]
                Path(more[0]).write_text(steps, encoding="utf-8")
            done = subprocess.run(["node", str(SCRIPT), str(page), *more], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if done.returncode == 2 and "Not checked" in done.stderr:
            self.skipTest(done.stderr.strip())
        return done.returncode, done.stdout + done.stderr

    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("Node is not installed")

    def test_steps_are_used_and_data_survives_reopening(self):
        code, said = self.run_on(
            steps='await fill("#n", "Emma"); await click("Save"); see("hello EMMA");\n// reopen\nif (document.querySelector("#n").value !== "") throw Error("reopen did not reload");\nsee("Hello Emma"); gone("nobody");'
        )
        self.assertEqual(code, 0, said)
        self.assertIn("every step worked", said)

    def test_what_a_person_would_notice_fails(self):
        for given, expected in [
            ({"script": "missing();"}, "at page.html, line 2, column"),
            ({"script": "for(let i=0;i<3;i++)setTimeout(()=>missing());"}, "(3 times)"),
            ({"extra": "<div style='width:900px'>wide</div>"}, "sideways"),
            ({"steps": 'see("Goodbye");'}, "Expected to see"),
            ({"steps": 'await click("Delete");'}, "Nothing to click"),
            ({"extra": "<div style='position:fixed;inset:0'></div>", "steps": 'await click("Save");'}, "covered"),
            ({"extra": "<input id=agree type=checkbox disabled>", "steps": 'await fill("#agree", true);'}, "switched off"),
            ({"extra": "<div id=w style='width:900px'>wide</div><button onclick='w.remove()'>Shrink</button>", "steps": 'await click("Shrink");'}, "sideways"),
        ]:
            with self.subTest(expected):
                code, said = self.run_on(**given)
                self.assertEqual(code, 1, said)
                self.assertIn(expected, said)

    def test_only_opening_a_page_does_not_claim_more(self):
        self.assertIn("Nothing was clicked", self.run_on()[1])


if __name__ == "__main__":
    unittest.main()
