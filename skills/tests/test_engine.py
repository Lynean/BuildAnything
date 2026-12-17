"""The launcher reaches the real engine from an unrelated folder, and says so plainly when there isn't one."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LAUNCHER = Path(__file__).resolve().parents[1] / "buildanything/scripts/engine.py"


class LauncherTests(unittest.TestCase):
    def run_it(self, folder, *args, **env):
        return subprocess.run([sys.executable, str(LAUNCHER), *args], cwd=folder, env={**os.environ, **env},
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_create_and_view_from_another_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            data = str(Path(folder) / "my projects")
            made = self.run_it(folder, "--data-dir", data, "create", "--name", "Lamp", "--aim", "Clap")
            self.assertEqual(made.returncode, 0, made.stderr)
            shown = self.run_it(folder, "--data-dir", data, "view", json.loads(made.stdout)["id"], "--no-open")
            self.assertTrue(Path(json.loads(shown.stdout)["page"]).is_file(), shown.stderr)

    def test_a_wrong_home_is_reported_not_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.run_it(folder, "projects", BUILDANYTHING_HOME=folder)
            self.assertEqual(result.returncode, 3)
            self.assertIn("BUILDANYTHING_HOME", result.stderr)


if __name__ == "__main__":
    unittest.main()
