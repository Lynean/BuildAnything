"""Unit tests for skills/buildanything/scripts/pcb_check.py covering C01-C25."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "skills" / "buildanything" / "scripts" / "pcb_check.py"
SKILL_MD = REPO_ROOT / "skills" / "buildanything" / "SKILL.md"
ENG_MD = REPO_ROOT / "skills" / "buildanything" / "references" / "engineering.md"
PACKAGE_PY = REPO_ROOT / "skills" / "package.py"


def _write_pdf(path: Path, body: bytes | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if body is not None:
        path.write_bytes(body)
        return
    try:
        import fitz  # type: ignore

        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 72), "1. Pinout Configuration\nPin 1 VDD, Pin 2 GND\n2. Package Dimensions")
        doc.save(str(path))
        doc.close()
    except ImportError:
        path.write_bytes(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n")


def _make_clean_pro(path: Path, erc_exclusions: list | None = None, drc_exclusions: list | None = None, sevs: dict | None = None) -> None:
    proj = {
        "board": {"design_settings": {"drc_exclusions": drc_exclusions or []}},
        "erc": {
            "erc_exclusions": erc_exclusions or [],
            "rule_severities": sevs or {
                "pin_not_connected": "error",
                "power_pin_not_driven": "error",
                "unannotated": "error",
                "duplicate_reference": "error",
            },
        },
    }
    path.write_text(json.dumps(proj, indent=2), encoding="utf-8")


def _make_sch(path: Path, ref_pins: dict[str, int], extra_blocks: str = "") -> None:
    parts = [
        '(kicad_sch (version 20250114)',
        '  (lib_symbols (symbol "LIB:FAKE_48" (symbol "FAKE_48_1_1" ' + " ".join(f'(pin passive line (at 0 0 0) (number "{i}"))' for i in range(1, 49)) + ')))',
    ]
    for ref, count in ref_pins.items():
        pins_s = " ".join(f'(pin "{i}" (uuid "p-{ref}-{i}"))' for i in range(1, count + 1))
        parts.append(
            f'  (symbol (lib_id "LIB:PART") (at 10 10 0) (unit 1)'
            f' (property "Reference" "{ref}" (at 0 0 0)) {pins_s})'
        )
    if extra_blocks:
        parts.append(extra_blocks)
    parts.append(")")
    path.write_text("\n".join(parts), encoding="utf-8")


def _make_pcb(path: Path, ref_pads: dict[str, list[str]]) -> None:
    parts = ['(kicad_pcb (version 20241229)']
    for ref, pads in ref_pads.items():
        pads_s = " ".join(
            f'(pad "{p}" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu"))' for p in pads
        )
        parts.append(
            f'  (footprint "FP:TEST" (layer "F.Cu") (at 5 5)'
            f' (property "Reference" "{ref}" (at 0 0 0)) {pads_s})'
        )
    parts.append(")")
    path.write_text("\n".join(parts), encoding="utf-8")


def _make_fake_kicad_cli(
    directory: Path,
    erc_json: dict | None = None,
    drc_json: dict | None = None,
    rc: int = 0,
    stderr: str = "",
    write_reports: bool = True,
) -> Path:
    """Create a cross-platform fake kicad-cli wrapper (.cmd on Windows, sh on POSIX)."""
    py_script = directory / "_fake_kicad_cli.py"
    py_script.write_text(
        f"""import json, sys
from pathlib import Path
args = sys.argv[1:]
mode = args[0] if args else ""
out_path = None
for i, a in enumerate(args):
    if a == "--output" and i + 1 < len(args):
        out_path = Path(args[i + 1])
if {stderr!r}:
    sys.stderr.write({stderr!r} + "\\n")
if {write_reports!r} and out_path is not None:
    data = {erc_json!r} if mode == "sch" else {drc_json!r}
    if data is not None:
        out_path.write_text(json.dumps(data), encoding="utf-8")
sys.exit({rc})
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        wrapper = directory / "kicad-cli.cmd"
        wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{py_script}" %*\r\n', encoding="utf-8")
    else:
        wrapper = directory / "kicad-cli"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py_script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return wrapper


def _run_check(args: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
    )


class TestPcbCheck(unittest.TestCase):
    def test_C01_drc_and_erc_violations_caught_even_when_kicad_cli_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            cli = _make_fake_kicad_cli(
                root,
                erc_json={"sheets": [{"violations": [{"type": "pin_not_connected"}]}]},
                drc_json={"violations": [{"type": "shorting_items"}], "unconnected_items": [], "schematic_parity": []},
                rc=0,
            )
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli), "--json"])
            self.assertEqual(res.returncode, 1)
            data = json.loads(res.stdout)
            joined = " ".join(data["problems"])
            self.assertIn("ERC", joined)
            self.assertIn("DRC", joined)

    def test_C02_corrupt_board_or_unsupported_kicad_cli_never_reuses_stale_reports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            # Unsupported kicad-cli (lacks sch erc)
            cli_old = _make_fake_kicad_cli(root, rc=1, stderr="unknown command: erc", write_reports=False)
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli_old), "--json"])
            self.assertEqual(res.returncode, 2)
            self.assertIn("Not checked", res.stdout)
            # Corrupt PCB file
            (kd / "main.kicad_pcb").write_text("(kicad_pcb (unclosed", encoding="utf-8")
            cli_ok = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli_ok)])
            self.assertNotEqual(res2.returncode, 0)

    def test_C03_empty_or_incomplete_kicad_dir_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 48}]}), encoding="utf-8")
            empty = root / "empty_kicad"
            empty.mkdir()
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": []}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(empty), "--kicad-cli", str(cli)])
            self.assertEqual(res.returncode, 1)
            # Only .kicad_sch, no .kicad_pcb
            _make_sch(empty / "main.kicad_sch", {"U1": 48})
            _make_clean_pro(empty / "main.kicad_pro")
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(empty), "--kicad-cli", str(cli)])
            self.assertEqual(res2.returncode, 1)

    def test_C04_html_empty_and_missing_pdfs_all_reported(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            ds.mkdir()
            (ds / "u1.pdf").write_text("<!DOCTYPE html><title>Just a moment...</title>", encoding="utf-8")
            (ds / "u2.pdf").write_bytes(b"")
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "U1", "datasheet": "u1.pdf"},
                {"ref": "U2", "datasheet": "u2.pdf"},
                {"ref": "U3", "datasheet": "u3.pdf"},
            ]}), encoding="utf-8")
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(ds), "--json"])
            self.assertEqual(res.returncode, 1)
            probs = json.loads(res.stdout)["problems"]
            self.assertEqual(len(probs), 3)
            self.assertTrue(any("U1" in p and "%PDF-" in p for p in probs))
            self.assertTrue(any("U2" in p and "empty" in p for p in probs))
            self.assertTrue(any("U3" in p and "missing" in p for p in probs))

    def test_C05_active_parts_without_datasheet_field_are_caught(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "ds").mkdir()
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "U4", "value": "AMS1117-3.3"},
                {"ref": "Q1"},
                {"ref": "D2"},
            ]}), encoding="utf-8")
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--json"])
            self.assertEqual(res.returncode, 1)
            probs = json.loads(res.stdout)["problems"]
            for ref in ("U4", "Q1", "D2"):
                self.assertTrue(any(p.startswith(f"{ref}:") for p in probs))

    def test_C06_grouped_bom_rows_expand_and_check_every_ref(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "ds").mkdir()
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "R1, U2, U3", "qty": 3},
                {"refs": ["U4", "U5"], "pin_count": 8},
            ]}), encoding="utf-8")
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--json"])
            self.assertEqual(res.returncode, 1)
            probs = json.loads(res.stdout)["problems"]
            for ref in ("U2", "U3", "U4", "U5"):
                self.assertTrue(any(p.startswith(f"{ref}:") for p in probs))

    def test_C07_C08_missing_or_wrong_kicad_cli_exits_2_and_reports_datasheet_errors_too(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            ds.mkdir()
            (ds / "u1.pdf").write_text("<html>blocked</html>", encoding="utf-8")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            # C07: bad PDF + wrong --kicad-cli
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(ds), "--kicad-dir", str(kd), "--kicad-cli", str(root / "nope.exe"), "--json"])
            self.assertEqual(res.returncode, 2)
            data = json.loads(res.stdout)
            self.assertTrue(any("U1" in p for p in data["problems"]))
            self.assertTrue(any("Not checked" in nc for nc in data["not_checked"]))
            # C08: clean PDF + wrong --kicad-cli (does not silently fall back to PATH)
            _write_pdf(ds / "u1.pdf")
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(ds), "--kicad-dir", str(kd), "--kicad-cli", str(root / "nope.exe"), "--json"])
            self.assertEqual(res2.returncode, 2)
            self.assertEqual(json.loads(res2.stdout)["problems"], [])

    def test_C09_multi_unit_ic_pins_combined(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "lm358.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "lm358.pdf", "pin_count": 8}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            multi_sch = """(kicad_sch (version 20250114)
              (symbol (lib_id "A:LM358") (unit 1) (property "Reference" "U1" (at 0 0 0)) (pin "1") (pin "2") (pin "3"))
              (symbol (lib_id "A:LM358") (unit 2) (property "Reference" "U1" (at 0 0 0)) (pin "5") (pin "6") (pin "7"))
              (symbol (lib_id "A:LM358") (unit 3) (property "Reference" "U1" (at 0 0 0)) (pin "4") (pin "8"))
            )"""
            (kd / "main.kicad_sch").write_text(multi_sch, encoding="utf-8")
            _make_pcb(kd / "main.kicad_pcb", {"U1": [str(i) for i in range(1, 9)]})
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_C10_C11_placeholder_pins_and_missing_part_caught(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u2.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U2", "datasheet": "u2.pdf", "pin_count": 48}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            # Placeholder 8-pin symbol (despite 48-pin unused lib_symbols!) vs 48-pad PCB
            _make_sch(kd / "main.kicad_sch", {"U2": 8})
            _make_pcb(kd / "main.kicad_pcb", {"U2": [str(i) for i in range(1, 49)]})
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli), "--json"])
            self.assertEqual(res.returncode, 1)
            self.assertTrue(any("schematic" in p and "8" in p and "48" in p for p in json.loads(res.stdout)["problems"]))
            # 48-pin symbol vs 8-pad PCB
            _make_sch(kd / "main.kicad_sch", {"U2": 48})
            _make_pcb(kd / "main.kicad_pcb", {"U2": [str(i) for i in range(1, 9)]})
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli), "--json"])
            self.assertEqual(res2.returncode, 1)
            self.assertTrue(any("PCB" in p and "8" in p and "48" in p for p in json.loads(res2.stdout)["problems"]))
            # C11: U2 missing from PCB completely
            _make_pcb(kd / "main.kicad_pcb", {"U6": [str(i) for i in range(1, 49)]})
            res3 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli), "--json"])
            self.assertEqual(res3.returncode, 1)
            self.assertTrue(any("U2" in p and "not found on PCB" in p for p in json.loads(res3.stdout)["problems"]))

    def test_C12_qfn_split_thermal_pads_and_unnumbered_npth_holes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u3.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U3", "datasheet": "u3.pdf", "pin_count": 33}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U3": 33})
            # 32 perimeter pads + 9 thermal pads all numbered "33" + 2 unnumbered NPTH holes ""
            pads = [str(i) for i in range(1, 33)] + ["33"] * 9 + ["", ""]
            _make_pcb(kd / "main.kicad_pcb", {"U3": pads})
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_C13_reused_subsheet_instances_and_root_erc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "ic.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "U1", "datasheet": "ic.pdf", "pin_count": 8},
                {"ref": "U2", "datasheet": "ic.pdf", "pin_count": 8},
            ]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "root.kicad_pro")
            (kd / "root.kicad_sch").write_text(
                '(kicad_sch (version 20250114) (sheet (property "Sheetfile" "channel.kicad_sch" (at 0 0 0))))',
                encoding="utf-8",
            )
            pins_s = " ".join(f'(pin "{i}")' for i in range(1, 9))
            (kd / "channel.kicad_sch").write_text(
                f'(kicad_sch (version 20250114) (symbol (lib_id "A:IC") {pins_s}'
                f' (instances (project "root" (path "/a" (reference "U1") (unit 1)) (path "/b" (reference "U2") (unit 1))))))',
                encoding="utf-8",
            )
            _make_pcb(kd / "root.kicad_pcb", {"U1": [str(i) for i in range(1, 9)], "U2": [str(i) for i in range(1, 9)]})
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_C14_C15_disabled_erc_rules_and_exclusions_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            # C14: each critical rule disabled one at a time
            for rule in ("power_pin_not_driven", "pin_not_connected", "unannotated", "duplicate_reference"):
                sevs = {"pin_not_connected": "error", "power_pin_not_driven": "error", "unannotated": "error", "duplicate_reference": "error"}
                sevs[rule] = "ignore"
                _make_clean_pro(kd / "main.kicad_pro", sevs=sevs)
                res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli), "--json"])
                self.assertEqual(res.returncode, 1)
                self.assertTrue(any(rule in p for p in json.loads(res.stdout)["problems"]))
            # C15: ERC exclusions & DRC exclusions
            _make_clean_pro(kd / "main.kicad_pro", erc_exclusions=["pin_not_connected|abc"])
            res_e = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(res_e.returncode, 1)
            _make_clean_pro(kd / "main.kicad_pro", drc_exclusions=["clearance|xyz"])
            res_d = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(res_d.returncode, 1)

    def test_C16_schematic_parity_and_unconnected_items_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            cli_par = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": [{"type": "missing_footprint"}]})
            res1 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli_par)])
            self.assertEqual(res1.returncode, 1)
            cli_unc = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [{"type": "unconnected"}], "schematic_parity": []})
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli_unc)])
            self.assertEqual(res2.returncode, 1)

    def test_C17_utf8_bom_non_ascii_and_spaces_in_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "my ring project"
            ds = root / "ds"
            _write_pdf(ds / "u1.pdf")
            bom_p = root / "bom.json"
            bom_p.write_bytes(json.dumps({"components": [{"ref": "U1", "value": "4.7µF 10kΩ", "datasheet": "u1.pdf"}]}).encode("utf-8-sig"))
            res = _run_check(["--bom", str(bom_p), "--datasheets", str(ds), "--json"])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue(json.loads(res.stdout)["ok"])

    def test_C18_C19_malformed_bom_and_clean_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            _write_pdf(ds / "u1.pdf")
            # Truncated, {}, [], missing bom -> exit 2 with valid JSON
            for idx, txt in enumerate(["{bad", "{}", "[]"]):
                bp = root / f"b{idx}.json"
                bp.write_text(txt, encoding="utf-8")
                res = _run_check(["--bom", str(bp), "--datasheets", str(ds), "--json"])
                self.assertEqual(res.returncode, 2)
                self.assertEqual(json.loads(res.stdout)["exit_code"], 2)
            res_m = _run_check(["--bom", str(root / "missing.json"), "--datasheets", str(ds), "--json"])
            self.assertEqual(res_m.returncode, 2)
            self.assertEqual(json.loads(res_m.stdout)["exit_code"], 2)
            # Bare list + string pin_count "4" -> works
            bp_ok = root / "list_bom.json"
            bp_ok.write_text(json.dumps([{"ref": "U1", "datasheet": "u1.pdf", "pin_count": "4"}]), encoding="utf-8")
            res_ok = _run_check(["--bom", str(bp_ok), "--datasheets", str(ds), "--json"])
            self.assertEqual(res_ok.returncode, 0)
            self.assertEqual(json.loads(res_ok.stdout)["exit_code"], 0)

    def test_C20_url_or_path_traversal_datasheet_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            _write_pdf(ds / "lm358.pdf")
            _write_pdf(root / "outside.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "U1", "datasheet": "https://www.ti.com/lit/ds/symlink/lm358.pdf"},
                {"ref": "U2", "datasheet": "../outside.pdf"},
            ]}), encoding="utf-8")
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(ds), "--json"])
            self.assertEqual(res.returncode, 1)
            probs = json.loads(res.stdout)["problems"]
            self.assertEqual(len(probs), 2)

    def test_C21_D_prefix_opt_out_and_DS1_not_false_positive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            ds.mkdir()
            (root / "bom.json").write_text(json.dumps({"components": [
                {"ref": "D1", "require_datasheet": False},
                {"ref": "DS1"},
                {"ref": "DISP1"},
            ]}), encoding="utf-8")
            res = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(ds)])
            self.assertEqual(res.returncode, 0, res.stdout)

    def test_C22_C23_ignores_autosave_and_backups_and_leaves_no_litter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_pdf(root / "ds" / "u1.pdf")
            (root / "bom.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "main.kicad_pro")
            _make_sch(kd / "main.kicad_sch", {"U1": 4})
            _make_pcb(kd / "main.kicad_pcb", {"U1": ["1", "2", "3", "4"]})
            # Broken autosave and backups files should be ignored
            (kd / "_autosave-main.kicad_sch").write_text("(broken", encoding="utf-8")
            (kd / "backups").mkdir()
            (kd / "backups" / "old.kicad_pcb").write_text("(broken", encoding="utf-8")
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})

            before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in kd.iterdir() if p.is_file()}
            res1 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)], cwd=kd)
            res2 = _run_check(["--bom", str(root / "bom.json"), "--datasheets", str(root / "ds"), "--kicad-dir", str(kd), "--kicad-cli", str(cli)], cwd=kd)
            after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in kd.iterdir() if p.is_file()}
            self.assertEqual(res1.returncode, 0, res1.stdout)
            self.assertEqual(res2.returncode, 0, res2.stdout)
            self.assertEqual(before, after)

    def test_C24_package_install_bundles_pcb_check_to_all_three_targets(self) -> None:
        r1 = subprocess.run([sys.executable, str(PACKAGE_PY), "--install"], capture_output=True, text=True)
        r2 = subprocess.run([sys.executable, str(PACKAGE_PY), "--install"], capture_output=True, text=True)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        src_bytes = SCRIPT.read_bytes()
        home = Path.home()
        for target in (".claude", ".codex", ".agents"):
            installed = home / target / "skills" / "buildanything" / "scripts" / "pcb_check.py"
            self.assertTrue(installed.exists(), f"Missing in {target}")
            self.assertEqual(installed.read_bytes(), src_bytes)
            h = subprocess.run([sys.executable, str(installed), "--help"], cwd=str(home), capture_output=True, text=True)
            self.assertEqual(h.returncode, 0)

    def test_C25_short_path_links_simulation_and_engineering_docs_clean(self) -> None:
        skill_txt = SKILL_MD.read_text(encoding="utf-8")
        short_section = skill_txt.split("## Full path")[0]
        self.assertIn("references/engineering.md", short_section)
        self.assertIn("## Simulation", short_section)
        eng_txt = ENG_MD.read_text(encoding="utf-8")
        self.assertIn("pcb_check.py", eng_txt)
        self.assertIn("unverified / NOT fab-ready", eng_txt)

    def test_review_fixes_explicit_require_datasheet_isolated_designs_and_honest_pass_msg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            _write_pdf(ds / "u1.pdf")
            # Review #1: require_datasheet=True on non-U/Q/D ref M1 must fail if missing PDF
            (root / "bom_m1.json").write_text(json.dumps({"components": [{"ref": "M1", "require_datasheet": True}]}), encoding="utf-8")
            r1 = _run_check(["--bom", str(root / "bom_m1.json"), "--datasheets", str(ds)])
            self.assertEqual(r1.returncode, 1)
            self.assertIn("M1", r1.stdout)
            # Review #5: datasheet-only pass must NOT claim KiCad ERC/DRC ran
            (root / "bom_ok.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf"}]}), encoding="utf-8")
            r5 = _run_check(["--bom", str(root / "bom_ok.json"), "--datasheets", str(ds)])
            self.assertEqual(r5.returncode, 0)
            self.assertNotIn("ERC/DRC", r5.stdout)
            # Review #2: two separate designs with U1 (pins 1,2 and pins 3,4) must NOT merge to pass pin_count=4
            kd = root / "kicad"
            kd.mkdir()
            _make_clean_pro(kd / "a.kicad_pro")
            _make_clean_pro(kd / "b.kicad_pro")
            (kd / "a.kicad_sch").write_text('(kicad_sch (version 20250114) (symbol (property "Reference" "U1" (at 0 0 0)) (pin "1") (pin "2")))', encoding="utf-8")
            (kd / "b.kicad_sch").write_text('(kicad_sch (version 20250114) (symbol (property "Reference" "U1" (at 0 0 0)) (pin "3") (pin "4")))', encoding="utf-8")
            _make_pcb(kd / "a.kicad_pcb", {"U1": ["1", "2"]})
            _make_pcb(kd / "b.kicad_pcb", {"U1": ["3", "4"]})
            (root / "bom_u1.json").write_text(json.dumps({"components": [{"ref": "U1", "datasheet": "u1.pdf", "pin_count": 4}]}), encoding="utf-8")
            cli = _make_fake_kicad_cli(root, erc_json={"sheets": [{"violations": []}]}, drc_json={"violations": [], "unconnected_items": [], "schematic_parity": []})
            r2 = _run_check(["--bom", str(root / "bom_u1.json"), "--datasheets", str(ds), "--kicad-dir", str(kd), "--kicad-cli", str(cli)])
            self.assertEqual(r2.returncode, 1)
            self.assertIn("expected 4", r2.stdout)

    def test_multi_pdf_list_doc_index_and_unreadable_pdf_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = root / "ds"
            _write_pdf(ds / "u1_ds.pdf")
            _write_pdf(ds / "u1_sim.pdf")
            # Multi-PDF list passes when both exist and generates DOCS_INDEX.md
            bom_p = root / "bom.json"
            bom_p.write_text(json.dumps({"components": [
                {"ref": "U1", "mpn": "MOD-1", "role": "RF MCU", "datasheets": ["u1_ds.pdf", "u1_sim.pdf"]},
                {"ref": "BT1", "mpn": "CELL-50", "role": "50mAh LiPo"},
            ]}), encoding="utf-8")
            idx_p = root / "DOCS_INDEX.md"
            r = _run_check(["--bom", str(bom_p), "--datasheets", str(ds), "--doc-index", str(idx_p)])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            idx_txt = idx_p.read_text(encoding="utf-8")
            self.assertIn("u1_ds.pdf", idx_txt)
            self.assertIn("u1_sim.pdf", idx_txt)
            self.assertIn("BT1", idx_txt)
            # Removing companion PDF from list must fail
            (ds / "u1_sim.pdf").unlink()
            r2 = _run_check(["--bom", str(bom_p), "--datasheets", str(ds)])
            self.assertEqual(r2.returncode, 1)
            self.assertIn("u1_sim.pdf", r2.stdout)
            # If fitz is installed, verify a real blank (no-text) PDF is caught as unreadable
            try:
                import fitz  # type: ignore
            except ImportError:
                return
            doc = fitz.open()
            doc.new_page()  # blank image-only/no-text page
            doc.save(str(ds / "blank.pdf"))
            doc.close()
            bom_b = root / "bom_blank.json"
            bom_b.write_text(json.dumps({"components": [{"ref": "U2", "datasheet": "blank.pdf"}]}), encoding="utf-8")
            r3 = _run_check(["--bom", str(bom_b), "--datasheets", str(ds)])
            self.assertEqual(r3.returncode, 1)
            self.assertIn("unreadable text", r3.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
