import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "buildanything" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_gate  # noqa: E402
import fab_pack  # noqa: E402


class TestFabPack(unittest.TestCase):
    def test_packages_bom_csv_cad_docs_and_blocks_on_stale_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bom = root / "bom.json"
            bom.write_text(json.dumps({
                "project": "Demo Ring",
                "components": [
                    {"ref": "U1", "mpn": "NRF52833", "package": "QFN-40", "qty": 1, "unit_usd": "4.50", "role": "MCU", "datasheets": ["a.pdf", "b.pdf"]},
                    {"ref": "R1-R2", "mpn": "RC0402", "package": "0402", "qty": 2, "unit_usd": "0.05", "role": "Pullups"},
                ],
            }), encoding="utf-8")
            cad_dir = root / "cad"
            cad_dir.mkdir()
            (cad_dir / "shell.stl").write_bytes(b"solid demo\nendsolid demo\n")
            docs = root / "DOCS_INDEX.md"
            docs.write_text("# Docs\n", encoding="utf-8")
            ev = root / "evidence.json"

            # Record passing check bound to bom.json
            rc = evidence_gate.main([
                "record", "--manifest", str(ev), "--id", "verify",
                "--inputs", "bom.json", "--", sys.executable, "-c", "print('ok')",
            ])
            self.assertEqual(rc, 0)

            out_dir = root / "out"
            rc, res = fab_pack.build_fab_pack(
                bom_path=bom, out_dir=out_dir, cad_dir=cad_dir,
                docs_index=docs, evidence_path=ev,
            )
            self.assertEqual(rc, 0)
            zp = Path(res["zip_path"])
            self.assertTrue(zp.is_file())
            with zipfile.ZipFile(zp) as zf:
                names = set(zf.namelist())
                self.assertIn("bom.csv", names)
                self.assertIn("MANIFEST.json", names)
                self.assertIn("cad/shell.stl", names)
                self.assertIn("DOCS_INDEX.md", names)
                csv_txt = zf.read("bom.csv").decode("utf-8")
                self.assertIn("NRF52833", csv_txt)
                self.assertIn("a.pdf; b.pdf", csv_txt)

            # Mutate bom.json -> fab_pack must refuse due to STALE evidence!
            bom.write_text(bom.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            rc2, res2 = fab_pack.build_fab_pack(
                bom_path=bom, out_dir=out_dir, cad_dir=cad_dir, evidence_path=ev,
            )
            self.assertEqual(rc2, 1)
            self.assertIn("Evidence gate failed", res2["error"])


if __name__ == "__main__":
    unittest.main()
