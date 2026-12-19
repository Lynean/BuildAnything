"""Manufacturing & release packager for BuildAnything hardware projects.

Exports KiCad Gerbers, drill files, and pick-and-place (CPL) CSVs via kicad-cli,
generates a standardized BOM CSV from bom.json, collects watertight 3D CAD exports
(.stl/.glb/.step) and DOCS_INDEX.md, writes a SHA-256 MANIFEST.json, and bundles
everything into a single fab-ready zip archive.

When --evidence evidence.json is supplied, refuses to package if any recorded check
is STALE, FAIL, or MISSING (fail-closed freshness gate).

Usage:
    python fab_pack.py --bom hardware/bom.json --kicad-dir hardware/kicad \
        --cad-dir hardware/cad --out-dir hardware/fab_release \
        [--evidence hardware/evidence.json] [--docs-index hardware/DOCS_INDEX.md]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import evidence_gate  # noqa: E402


def _find_kicad_cli() -> str | None:
    found = shutil.which("kicad-cli")
    if found:
        return found
    if os.name == "nt":
        for ver in ("10.0", "9.0", "8.0"):
            cand = Path(rf"C:\Program Files\KiCad\{ver}\bin\kicad-cli.exe")
            if cand.is_file():
                return str(cand)
    return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_-")
    return s or "hardware"


def write_bom_csv(bom_data: dict, out_csv: Path) -> int:
    comps = bom_data.get("components") or []
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Ref", "MPN", "Package", "Qty", "Unit_USD", "Total_USD", "Role", "Datasheets", "Source"])
        for c in comps:
            qty = int(c.get("qty", 1))
            unit = Decimal(str(c.get("unit_usd", "0")))
            total = (unit * qty).quantize(Decimal("0.01"))
            docs = []
            if isinstance(c.get("datasheet"), str) and c["datasheet"].strip():
                docs.append(c["datasheet"].strip())
            if isinstance(c.get("datasheets"), list):
                docs.extend(str(d).strip() for d in c["datasheets"] if str(d).strip())
            w.writerow([
                c.get("ref", ""),
                c.get("mpn", ""),
                c.get("package", ""),
                qty,
                f"{unit:.2f}",
                f"{total:.2f}",
                c.get("role", ""),
                "; ".join(docs),
                c.get("source", ""),
            ])
    return len(comps)


def export_kicad_fab(pcb_path: Path, board_out: Path, kicad_cli: str) -> list[str]:
    errors: list[str] = []
    gerber_dir = board_out / "gerbers"
    drill_dir = board_out / "drill"
    gerber_dir.mkdir(parents=True, exist_ok=True)
    drill_dir.mkdir(parents=True, exist_ok=True)
    cpl_csv = board_out / f"{pcb_path.stem}_cpl.csv"

    cmds = [
        ("gerbers", [kicad_cli, "pcb", "export", "gerbers", "-o", str(gerber_dir) + os.sep, str(pcb_path)]),
        ("drill", [kicad_cli, "pcb", "export", "drill", "-o", str(drill_dir) + os.sep, str(pcb_path)]),
        ("cpl", [kicad_cli, "pcb", "export", "pos", "--format", "csv", "--units", "mm", "-o", str(cpl_csv), str(pcb_path)]),
    ]
    for label, cmd in cmds:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            errors.append(f"kicad-cli {label} failed for {pcb_path.name}: {(proc.stderr or proc.stdout).strip()[:300]}")

    gerber_files = [p for p in gerber_dir.iterdir() if p.is_file()]
    if not gerber_files:
        errors.append(f"No Gerber files generated for {pcb_path.name}")
    elif any(p.stat().st_size == 0 for p in gerber_files):
        errors.append(f"Empty (0-byte) Gerber file generated for {pcb_path.name}")
    drill_files = [p for p in drill_dir.iterdir() if p.is_file()]
    if not drill_files:
        errors.append(f"No drill files generated for {pcb_path.name}")
    elif any(p.stat().st_size == 0 for p in drill_files):
        errors.append(f"Empty (0-byte) drill file generated for {pcb_path.name}")
    if not cpl_csv.is_file() or cpl_csv.stat().st_size == 0:
        errors.append(f"Empty or missing CPL CSV for {pcb_path.name}")
    return errors


def build_fab_pack(
    bom_path: Path,
    out_dir: Path,
    kicad_dir: Path | None = None,
    cad_dir: Path | None = None,
    docs_index: Path | None = None,
    evidence_path: Path | None = None,
    require_kicad: bool = False,
    pack_name: str | None = None,
) -> tuple[int, dict]:
    errors: list[str] = []
    warnings: list[str] = []

    if evidence_path is not None:
        rc_ev, rep_ev = evidence_gate.evaluate_status(evidence_path)
        if rc_ev != 0:
            return 1, {
                "error": "Evidence gate failed — re-run stale or failed checks before packaging for fab.",
                "evidence": rep_ev,
            }

    if not bom_path.is_file():
        return 1, {"error": f"BOM not found: {bom_path}"}
    bom_data = json.loads(bom_path.read_text(encoding="utf-8"))
    comps = bom_data.get("components")
    if not isinstance(comps, list) or len(comps) == 0:
        return 1, {"error": f"BOM has no components: {bom_path}"}
    proj_slug = _slug(pack_name or str(bom_data.get("project") or bom_path.parent.name))

    out_dir.mkdir(parents=True, exist_ok=True)
    out_resolved = out_dir.resolve()
    stage = (out_resolved / proj_slug).resolve()
    if not stage.is_relative_to(out_resolved) or stage == out_resolved:
        return 1, {"error": f"Refusing unsafe staging path: {stage}"}
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    # 1. BOM JSON + CSV
    shutil.copy2(bom_path, stage / "bom.json")
    bom_rows = write_bom_csv(bom_data, stage / "bom.csv")

    # 2. Docs index if present
    if docs_index and docs_index.is_file():
        shutil.copy2(docs_index, stage / docs_index.name)

    # 3. KiCad Gerbers / drill / CPL
    exported_boards: list[str] = []
    if kicad_dir is not None:
        if not kicad_dir.is_dir():
            errors.append(f"KiCad directory not found: {kicad_dir}")
        else:
            pcbs = sorted(kicad_dir.glob("*.kicad_pcb"))
            if not pcbs:
                errors.append(f"No .kicad_pcb files found in {kicad_dir}")
            else:
                kcli = _find_kicad_cli()
                if not kcli:
                    msg = "kicad-cli not found; cannot export Gerber/drill/CPL deliverables"
                    if require_kicad:
                        errors.append(msg)
                    else:
                        warnings.append(msg)
                else:
                    for pcb in pcbs:
                        b_out = stage / "pcb" / pcb.stem
                        b_errs = export_kicad_fab(pcb, b_out, kcli)
                        errors.extend(b_errs)
                        if not b_errs:
                            exported_boards.append(pcb.stem)

    # 4. 3D CAD exports (.stl, .glb, .step, .3mf)
    copied_cad: list[str] = []
    if cad_dir and cad_dir.is_dir():
        cad_out = stage / "cad"
        for ext in ("*.stl", "*.glb", "*.step", "*.stp", "*.3mf"):
            for f in sorted(cad_dir.glob(ext)):
                if f.stat().st_size == 0:
                    errors.append(f"Empty CAD deliverable: {f.name}")
                    continue
                cad_out.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, cad_out / f.name)
                copied_cad.append(f.name)

    if errors:
        return 1, {"errors": errors, "warnings": warnings}

    # 5. SHA-256 Manifest + Zip archive
    files_manifest: dict[str, dict] = {}
    for p in sorted(stage.rglob("*")):
        if p.is_file():
            rel = p.relative_to(stage).as_posix()
            files_manifest[rel] = {"bytes": p.stat().st_size, "sha256": _sha256(p)}

    manifest = {
        "schema": "buildanything.fab_pack.v1",
        "project": bom_data.get("project", proj_slug),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "bom_items": bom_rows,
        "exported_boards": exported_boards,
        "cad_files": copied_cad,
        "warnings": warnings,
        "files": files_manifest,
    }
    manifest_file = stage / "MANIFEST.json"
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    zip_path = out_dir / f"{proj_slug}_fab_pack.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=p.relative_to(stage).as_posix())

    manifest["zip_path"] = str(zip_path)
    manifest["zip_bytes"] = zip_path.stat().st_size
    return 0, manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Package verified hardware files into a fab-ready zip.")
    ap.add_argument("--bom", type=Path, required=True, help="Path to bom.json")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for fab pack")
    ap.add_argument("--kicad-dir", type=Path, default=None, help="Directory containing .kicad_pcb files")
    ap.add_argument("--cad-dir", type=Path, default=None, help="Directory containing .stl/.glb/.step files")
    ap.add_argument("--docs-index", type=Path, default=None, help="Optional DOCS_INDEX.md to include")
    ap.add_argument("--evidence", type=Path, default=None, help="Optional evidence.json freshness gate")
    ap.add_argument("--allow-missing-kicad", action="store_true", help="Warn instead of failing if kicad-cli is unavailable")
    ap.add_argument("--require-kicad", action="store_true", help="(Default when --kicad-dir is given) Fail if kicad-cli is unavailable")
    ap.add_argument("--name", default=None, help="Override release zip base name")
    args = ap.parse_args(argv)

    rc, res = build_fab_pack(
        bom_path=args.bom,
        out_dir=args.out_dir,
        kicad_dir=args.kicad_dir,
        cad_dir=args.cad_dir,
        docs_index=args.docs_index,
        evidence_path=args.evidence,
        require_kicad=(not args.allow_missing_kicad),
        pack_name=args.name,
    )
    if rc != 0:
        print("FAIL:", json.dumps(res, indent=2), file=sys.stderr)
        return rc
    print(
        f"PASS: Built {res['zip_path']} ({res['zip_bytes']} B, {len(res['files'])} files, "
        f"boards={res['exported_boards']}, cad={res['cad_files']})"
    )
    for w in res.get("warnings") or []:
        print(f"WARN: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
