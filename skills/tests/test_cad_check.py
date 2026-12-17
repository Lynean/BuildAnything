"""Tests for the Sculta headless 3D CAD checker (`cad_check.py`)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "buildanything" / "scripts" / "cad_check.py"


class CadCheckTests(unittest.TestCase):
    def _load(self):
        spec = importlib.util.spec_from_file_location("cad_check_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_missing_sculta_exits_not_checked(self):
        mod = self._load()
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "part.sculta"
            f.write_text("plate = box(10, 10, 2)\n", encoding="utf-8")
            with mock.patch.object(mod, "find_sculta", return_value=None):
                code, info = mod.check_model(f)
        self.assertEqual(code, 2)
        self.assertIn("Not checked", info["error"])

    def test_real_sculta_pass_size_fail_and_disconnected_components(self):
        mod = self._load()
        if not mod.find_sculta():
            self.skipTest("sculta is not installed")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good = root / "plate.sculta"
            good.write_text("plate = box(40, 25, 4) | cut(cyl(3, 10))\n", encoding="utf-8")
            stl = root / "plate.stl"
            png = root / "plate.png"
            svg = root / "plate.svg"

            # 1. Exact dimensions + watertight + exports written -> exit 0
            r_ok = subprocess.run(
                [sys.executable, str(SCRIPT), str(good), "--unit", "mm",
                 "--out", str(stl), "--render", str(png), "--draw", str(svg),
                 "--expect-size", "40x25x4", "--tol", "0.25", "--max-components", "1", "--json"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)
            data = json.loads(r_ok.stdout)
            self.assertTrue(data["ok"])
            self.assertTrue(stl.is_file() and stl.stat().st_size > 100)
            self.assertTrue(png.is_file() and png.stat().st_size > 100)
            self.assertTrue(svg.is_file() and svg.stat().st_size > 100)

            # 2. Wrong expected size -> exit 1
            r_bad_sz = subprocess.run(
                [sys.executable, str(SCRIPT), str(good), "--unit", "mm", "--expect-size", "50x25x4", "--tol", "0.25"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r_bad_sz.returncode, 1)
            self.assertIn("Size X", r_bad_sz.stderr)

            # 3. Disconnected floating geometry caught by --max-components 1 -> exit 1
            floating = root / "float.sculta"
            floating.write_text("part = box(10, 10, 4) | add(box(5, 5, 4) | move(30, 0, 0))\n", encoding="utf-8")
            r_float = subprocess.run(
                [sys.executable, str(SCRIPT), str(floating), "--unit", "mm", "--max-components", "1"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r_float.returncode, 1)
            self.assertIn("disconnected components", r_float.stderr)

            # 4. Syntax error -> exit 1
            broken = root / "bad.sculta"
            broken.write_text("part = unknown_prim(10)\n", encoding="utf-8")
            r_err = subprocess.run(
                [sys.executable, str(SCRIPT), str(broken), "--unit", "mm"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r_err.returncode, 1)


if __name__ == "__main__":
    unittest.main()
