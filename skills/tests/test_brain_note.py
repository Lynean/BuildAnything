import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "digital-brain" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import brain_note  # noqa: E402


class TestBrainNote(unittest.TestCase):
    def test_writes_obsidian_frontmatter_note(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td)
            rc = brain_note.main([
                "--vault", str(vault),
                "--title", "LiPo 0.5C Charge Limit",
                "--type", "gotcha",
                "--project", "MouseRing CDE3301",
                "--tags", "hardware", "lipo", "#battery",
                "--source", "LP551215.pdf",
                "--what", "Use 47 kOhm Rprog (21.3 mA).",
                "--why", "LP551215 caps charge at 25 mA (0.5C).",
                "--breaks", "22 kOhm over-charges by +82%.",
            ])
            self.assertEqual(rc, 0)
            note = vault / "engineering" / "lipo-0-5c-charge-limit.md"
            self.assertTrue(note.is_file())
            txt = note.read_text(encoding="utf-8")
            self.assertIn("type: gotcha", txt)
            self.assertIn("tags: [battery, hardware, lipo]", txt)
            self.assertIn("LP551215.pdf", txt)


if __name__ == "__main__":
    unittest.main()
