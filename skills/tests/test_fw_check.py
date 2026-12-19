import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "buildanything" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import fw_check  # noqa: E402


class TestFwCheck(unittest.TestCase):
    def test_clean_hal_core_passes_and_sdk_include_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            core = Path(td) / "core"
            core.mkdir()
            (core / "air_mouse.h").write_text("#include <stdint.h>\nvoid step(int16_t gx);\n", encoding="utf-8")
            (core / "air_mouse.c").write_text('#include "air_mouse.h"\nvoid step(int16_t gx) { (void)gx; }\n', encoding="utf-8")

            self.assertEqual(fw_check.check_hal_boundary(core), [])
            rc = fw_check.main(["--core-dir", str(core), "--", sys.executable, "-c", "print('ok')"])
            self.assertEqual(rc, 0)

            # Inject a direct vendor SDK header -> must fail!
            (core / "bad_driver.c").write_text('#include "nrfx_twim.h"\n', encoding="utf-8")
            viols = fw_check.check_hal_boundary(core)
            self.assertTrue(any("nrfx_twim.h" in v for v in viols))
            rc_bad = fw_check.main(["--core-dir", str(core)])
            self.assertEqual(rc_bad, 1)

    def test_python_hal_violation_and_binary_size_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            core = root / "core"
            core.mkdir()
            (core / "fsm.py").write_text("import machine\n", encoding="utf-8")
            viols = fw_check.check_hal_boundary(core)
            self.assertTrue(any("machine" in v for v in viols))

            # Clean python file + binary size check
            (core / "fsm.py").write_text("def mode(dist_mm: float) -> str:\n    return 'DESK' if dist_mm <= 15 else 'AIR'\n", encoding="utf-8")
            fw_bin = root / "app.bin"
            fw_bin.write_bytes(b"\x00" * 1024)
            self.assertEqual(fw_check.main(["--core-dir", str(core), "--bin", str(fw_bin), "--max-bytes", "2048"]), 0)
            self.assertEqual(fw_check.main(["--core-dir", str(core), "--bin", str(fw_bin), "--max-bytes", "512"]), 1)

    def test_catches_prefixed_c_vendor_header_and_rust_esp_idf_hal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            core = Path(td) / "core"
            core.mkdir()
            (core / "main.c").write_text("#include <vendor/stm32f4xx.h>\n", encoding="utf-8")
            (core / "lib.rs").write_text("use esp_idf_hal::i2c::I2cDriver;\n", encoding="utf-8")
            viols = fw_check.check_hal_boundary(core)
            self.assertTrue(any("vendor/stm32f4xx.h" in v for v in viols))
            self.assertTrue(any("esp_idf_hal" in v for v in viols))


if __name__ == "__main__":
    unittest.main()
