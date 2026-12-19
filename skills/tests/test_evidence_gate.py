import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "buildanything" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_gate  # noqa: E402


class TestEvidenceGate(unittest.TestCase):
    def test_record_fresh_pass_then_detects_stale_on_edit_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bom = root / "bom.json"
            bom.write_text('{"budget": 30}\n', encoding="utf-8")
            manifest = root / "evidence.json"

            rc = evidence_gate.main([
                "record", "--manifest", str(manifest), "--id", "verify_design",
                "--inputs", "bom.json", "--", sys.executable, "-c", "print('ok')",
            ])
            self.assertEqual(rc, 0)

            rc_st, rep = evidence_gate.evaluate_status(manifest, required=["verify_design"])
            self.assertEqual(rc_st, 0)
            self.assertEqual(rep["results"]["verify_design"]["state"], "FRESH_PASS")

            # Modifying bom.json must flip the recorded PASS to STALE
            bom.write_text('{"budget": 35}\n', encoding="utf-8")
            rc_st, rep = evidence_gate.evaluate_status(manifest, required=["verify_design"])
            self.assertEqual(rc_st, 1)
            self.assertEqual(rep["results"]["verify_design"]["state"], "STALE")
            self.assertIn("modified", rep["results"]["verify_design"]["reasons"][0])

            # Deleting bom.json must also report STALE
            bom.unlink()
            rc_st, rep = evidence_gate.evaluate_status(manifest)
            self.assertEqual(rc_st, 1)
            self.assertEqual(rep["results"]["verify_design"]["state"], "STALE")
            self.assertIn("deleted", rep["results"]["verify_design"]["reasons"][0])

    def test_failed_command_and_missing_required_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "app.py"
            src.write_text("x = 1\n", encoding="utf-8")
            manifest = root / "evidence.json"

            rc = evidence_gate.main([
                "record", "--manifest", str(manifest), "--id", "unit_tests",
                "--inputs", "app.py", "--", sys.executable, "-c", "import sys; sys.exit(1)",
            ])
            self.assertEqual(rc, 1)

            rc_st, rep = evidence_gate.evaluate_status(manifest, required=["unit_tests", "pcb_check"])
            self.assertEqual(rc_st, 1)
            self.assertEqual(rep["results"]["unit_tests"]["state"], "FAIL")
            self.assertEqual(rep["results"]["pcb_check"]["state"], "MISSING")


if __name__ == "__main__":
    unittest.main()
