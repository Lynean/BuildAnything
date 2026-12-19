"""Revision-bound evidence recorder and staleness gate for BuildAnything projects.

Records the SHA-256 digests of every input file whenever a verification command runs,
so later edits to BOMs, schematics, CAD, or code deterministically mark prior PASS
results as STALE until the check is actually re-run.

Usage:
    python evidence_gate.py record --manifest evidence.json --id verify_design \
        --inputs bom.json kicad/layout_export.json -- python verify_design.py
    python evidence_gate.py status --manifest evidence.json [--require verify_design ...]

Exit codes:
    0  Recorded command passed / all checked entries are FRESH_PASS
    1  Recorded command failed / one or more entries are STALE, FAIL, or MISSING
    2  Bad CLI arguments or missing manifest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_inputs(inputs: list[str], base_dir: Path) -> tuple[dict[str, str], list[str]]:
    digests: dict[str, str] = {}
    dirs: list[str] = []
    for raw in inputs:
        p = Path(raw)
        resolved = p if p.is_absolute() else (base_dir / p)
        if not resolved.exists():
            raise FileNotFoundError(f"Input file not found: {resolved}")
        if resolved.is_dir():
            dir_key = resolved.relative_to(base_dir).as_posix() if resolved.is_relative_to(base_dir) else str(resolved)
            dirs.append(dir_key)
            for child in sorted(resolved.rglob("*")):
                if child.is_file():
                    rel = child.relative_to(base_dir).as_posix() if child.is_relative_to(base_dir) else str(child)
                    digests[rel] = _sha256_file(child)
        else:
            key = resolved.relative_to(base_dir).as_posix() if resolved.is_relative_to(base_dir) else str(resolved)
            digests[key] = _sha256_file(resolved)
    return digests, dirs


def _load_manifest(path: Path) -> dict:
    if not path.exists():
        return {"schema": "buildanything.evidence.v1", "checks": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def record_check(
    manifest_path: Path,
    check_id: str,
    inputs: list[str],
    command: list[str],
    cwd: Path | None = None,
) -> tuple[int, dict]:
    base_dir = (cwd or manifest_path.resolve().parent).resolve()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    before_digests, before_dirs = _resolve_inputs(inputs, base_dir)

    proc = subprocess.run(command, cwd=str(base_dir), capture_output=True, text=True)
    after_digests, after_dirs = _resolve_inputs(inputs, base_dir)
    mutated = before_digests != after_digests

    entry = {
        "id": check_id,
        "command": command,
        "cwd": str(base_dir),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "exit_code": proc.returncode,
        "status": "PASS" if (proc.returncode == 0 and not mutated) else "FAIL",
        "inputs": before_digests,
        "input_dirs": sorted(set(before_dirs) | set(after_dirs)),
        "inputs_mutated_during_run": mutated,
        "stdout_tail": (proc.stdout or "")[-1200:],
        "stderr_tail": (proc.stderr or "")[-1200:],
    }

    manifest = _load_manifest(manifest_path)
    manifest.setdefault("checks", {})[check_id] = entry
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return (0 if (proc.returncode == 0 and not mutated) else 1), entry


def evaluate_status(manifest_path: Path, required: list[str] | None = None) -> tuple[int, dict]:
    if not manifest_path.exists():
        return 2, {"error": f"Manifest not found: {manifest_path}", "results": {}}
    manifest = _load_manifest(manifest_path)
    checks = manifest.get("checks", {})
    base_default = manifest_path.resolve().parent

    results: dict[str, dict] = {}
    all_fresh_pass = True

    names = list(checks.keys())
    for req in (required or []):
        if req not in names:
            names.append(req)

    if not names:
        return 1, {"error": "No checks recorded in manifest", "results": {}}

    for cid in names:
        if cid not in checks:
            results[cid] = {"state": "MISSING", "reasons": ["Not recorded in manifest"]}
            all_fresh_pass = False
            continue
        entry = checks[cid]
        base_dir = Path(entry.get("cwd", str(base_default)))
        reasons: list[str] = []
        if entry.get("exit_code") != 0 or entry.get("status") != "PASS":
            reasons.append(f"Last run failed (exit_code={entry.get('exit_code')})")

        stale_files: list[str] = []
        if entry.get("inputs_mutated_during_run"):
            stale_files.append("inputs mutated while check was running")
        recorded_inputs = entry.get("inputs") or {}
        for rel, recorded_hash in recorded_inputs.items():
            p = Path(rel)
            resolved = p if p.is_absolute() else (base_dir / p)
            if not resolved.exists():
                stale_files.append(f"{rel} (deleted)")
            else:
                cur_hash = _sha256_file(resolved)
                if cur_hash != recorded_hash:
                    stale_files.append(f"{rel} (modified)")
        for rel_dir in (entry.get("input_dirs") or []):
            dp = Path(rel_dir)
            dres = dp if dp.is_absolute() else (base_dir / dp)
            if not dres.is_dir():
                stale_files.append(f"{rel_dir} (directory deleted)")
                continue
            for child in sorted(dres.rglob("*")):
                if child.is_file():
                    ckey = child.relative_to(base_dir).as_posix() if child.is_relative_to(base_dir) else str(child)
                    if ckey not in recorded_inputs:
                        stale_files.append(f"{ckey} (added)")

        if stale_files:
            reasons.append("Inputs changed since verification: " + ", ".join(stale_files))
            state = "STALE"
            all_fresh_pass = False
        elif reasons:
            state = "FAIL"
            all_fresh_pass = False
        else:
            state = "FRESH_PASS"

        results[cid] = {
            "state": state,
            "timestamp_utc": entry.get("timestamp_utc"),
            "input_count": len(entry.get("inputs") or {}),
            "reasons": reasons,
        }

    return (0 if all_fresh_pass else 1), {"manifest": str(manifest_path), "results": results}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Revision-bound evidence recorder and staleness gate.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record", help="Run a verification command and bind its result to input SHA-256 hashes.")
    p_rec.add_argument("--manifest", type=Path, required=True, help="Path to evidence.json manifest")
    p_rec.add_argument("--id", required=True, help="Stable check identifier (e.g. verify_design, pcb_check)")
    p_rec.add_argument("--inputs", nargs="+", required=True, help="Input files or directories to hash")
    p_rec.add_argument("--cwd", type=Path, default=None, help="Working directory (default: manifest folder)")
    p_rec.add_argument("command", nargs=argparse.REMAINDER, help="Command to execute (prefix with --)")

    p_st = sub.add_parser("status", help="Re-hash inputs and report FRESH_PASS / STALE / FAIL / MISSING.")
    p_st.add_argument("--manifest", type=Path, required=True, help="Path to evidence.json manifest")
    p_st.add_argument("--require", nargs="*", default=[], help="Check IDs that must exist and be FRESH_PASS")
    p_st.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    args = ap.parse_args(argv)

    if args.cmd == "record":
        cmd = list(args.command)
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        if not cmd:
            print("ERROR: provide a command after --", file=sys.stderr)
            return 2
        try:
            rc, entry = record_check(args.manifest, args.id, args.inputs, cmd, cwd=args.cwd)
        except FileNotFoundError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        print(f"{entry['status']}: {entry['id']} (exit={rc}, hashed {len(entry['inputs'])} input(s))")
        return 0 if rc == 0 else 1

    rc, report = evaluate_status(args.manifest, required=args.require)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        if "error" in report:
            print(f"ERROR: {report['error']}", file=sys.stderr)
        for cid, info in report.get("results", {}).items():
            line = f"{info['state']:10s}  {cid}"
            if info.get("reasons"):
                line += "  — " + "; ".join(info["reasons"])
            print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
