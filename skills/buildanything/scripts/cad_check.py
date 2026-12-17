"""Headless 3D CAD checker backed by Sculta (`sculta-3d`).

Owns: running `sculta eval --strict --critique --json` on a `.sculta` model, enforcing watertight manifold geometry,
optional bounding-box / volume / component-count invariants, and exporting STL/STEP meshes, quad studio PNG renders,
and 3-view SVG blueprints. Needs Node + `sculta-3d` (`npm install -g sculta-3d`) and plain Python 3.11+.
Non-goals: judging aesthetic polish or replacing physical fit checks on a real printed/machined part.

    python cad_check.py part.sculta [--unit mm] [--scene] [--out part.stl] [--render preview.png] [--draw blueprint.svg]
        [--expect-size 40x25x4 --tol 0.25] [--min-volume 100] [--max-components 1] [--strict-lint]

Exit codes: 0 passed, 1 script/geometry/dimension failure, 2 not checked (sculta missing or bad usage).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def find_sculta() -> str | None:
    return shutil.which("sculta") or shutil.which("sculta.cmd")


def parse_size(spec: str) -> tuple[float, float, float]:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)\s*$", spec)
    if not m:
        raise ValueError(f"Invalid size '{spec}'; expected WxDxH (e.g. 40x25x4).")
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


def check_model(
    sculta_file: Path,
    *,
    unit: str = "mm",
    scene: bool = False,
    out_mesh: Path | None = None,
    render_png: Path | None = None,
    draw_svg: Path | None = None,
    expect_size: tuple[float, float, float] | None = None,
    tol: float = 0.25,
    min_volume: float | None = None,
    max_volume: float | None = None,
    max_components: int | None = None,
    strict_lint: bool = False,
    part_name: str = "",
) -> tuple[int, dict]:
    exe = find_sculta()
    if not exe:
        return 2, {"error": "Not checked: sculta is not installed. Install with: npm install -g sculta-3d"}
    if not sculta_file.is_file():
        return 2, {"error": f"No such file: {sculta_file}"}

    cmd = [exe, "eval", "--unit", unit, "--strict", "--critique", "--json"]
    if scene:
        cmd.append("--scene")
    if out_mesh:
        cmd.extend(["--out", str(out_mesh)])
    if render_png:
        cmd.extend(["--render", str(render_png)])
    if draw_svg:
        cmd.extend(["--draw", str(draw_svg)])
    cmd.append(str(sculta_file))

    try:
        done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except subprocess.TimeoutExpired:
        return 1, {"error": "sculta timed out after 120 seconds."}

    raw = done.stdout.strip()
    obs = None
    if "{" in raw:
        try:
            obs = json.loads(raw[raw.index("{"):])
        except ValueError:
            obs = None

    if done.returncode != 0 or not obs or not obs.get("ok"):
        detail = (done.stderr or raw or f"sculta exited with code {done.returncode}")[-600:]
        return 1, {"error": f"sculta eval failed (exit {done.returncode}): {detail}", "raw": obs}

    parts = obs.get("parts") or {}
    if not parts:
        return 1, {"error": "Model produced zero parts.", "raw": obs}

    problems: list[str] = []
    targets = {part_name: parts[part_name]} if part_name and part_name in parts else parts
    if part_name and part_name not in parts:
        problems.append(f"Part '{part_name}' not found (available: {', '.join(parts.keys())}).")

    total_vol = 0.0
    for pname, info in targets.items():
        if not info.get("watertight", False):
            problems.append(f"Part '{pname}' is not watertight.")
        if info.get("non_manifold_edges", 0) > 0 or info.get("non_manifold_verts", 0) > 0:
            problems.append(f"Part '{pname}' has non-manifold geometry (edges={info.get('non_manifold_edges')}, verts={info.get('non_manifold_verts')}).")
        if info.get("boundary_edges", 0) > 0:
            problems.append(f"Part '{pname}' has {info.get('boundary_edges')} open boundary edges.")
        if info.get("degenerate_faces", 0) > 0:
            problems.append(f"Part '{pname}' has {info.get('degenerate_faces')} degenerate faces.")
        if info.get("nan_verts", 0) > 0:
            problems.append(f"Part '{pname}' has NaN vertices.")
        if max_components is not None and info.get("components", 1) > max_components:
            problems.append(f"Part '{pname}' has {info.get('components')} disconnected components (max {max_components}).")
        total_vol += float(info.get("volume") or 0.0)

    if expect_size is not None and targets:
        if scene and len(targets) > 1:
            mins = [min(float(p["bbox_min"][i]) for p in targets.values()) for i in range(3)]
            maxs = [max(float(p["bbox_max"][i]) for p in targets.values()) for i in range(3)]
            actual = [maxs[i] - mins[i] for i in range(3)]
        else:
            last_part = list(targets.values())[-1]
            actual = [float(x) for x in last_part.get("size", [0, 0, 0])]
        for axis, exp_v, act_v in zip(("X", "Y", "Z"), expect_size, actual):
            if abs(act_v - exp_v) > tol:
                problems.append(f"Size {axis} is {act_v:.3f}{unit}, expected {exp_v:.3f}{unit} (±{tol}{unit}).")

    if min_volume is not None and total_vol < min_volume:
        problems.append(f"Total volume {total_vol:.2f} {unit}^3 is below minimum {min_volume:.2f}.")
    if max_volume is not None and total_vol > max_volume:
        problems.append(f"Total volume {total_vol:.2f} {unit}^3 exceeds maximum {max_volume:.2f}.")

    lint = obs.get("lint") or {}
    findings = lint.get("findings") or []
    if strict_lint and findings:
        problems.append(f"Sculta lint reported {len(findings)} finding(s): {findings[:3]}")

    if out_mesh and not out_mesh.is_file():
        problems.append(f"Expected output mesh was not written: {out_mesh}")
    if render_png and not render_png.is_file():
        problems.append(f"Expected studio render was not written: {render_png}")
    if draw_svg and not draw_svg.is_file():
        problems.append(f"Expected blueprint SVG was not written: {draw_svg}")

    summary = {
        "ok": len(problems) == 0,
        "unit": unit,
        "elapsed_ms": obs.get("elapsed_ms"),
        "parts": {k: {"size": v.get("size"), "volume": round(float(v.get("volume") or 0), 3), "tris": v.get("tris"), "watertight": v.get("watertight"), "components": v.get("components")} for k, v in targets.items()},
        "lint_findings": len(findings),
        "problems": problems,
    }
    return (0 if not problems else 1), summary


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, help="Path to .sculta file")
    p.add_argument("--unit", default="mm", choices=["m", "cm", "mm", "um", "in", "ft"])
    p.add_argument("--scene", action="store_true", help="Export/check all parts as a combined scene")
    p.add_argument("--part", default="", help="Check only a specific named part")
    p.add_argument("--out", type=Path, default=None, help="Output mesh path (.stl, .step, .3mf, .glb, .obj)")
    p.add_argument("--render", type=Path, default=None, help="Output quad studio render PNG")
    p.add_argument("--draw", type=Path, default=None, help="Output 3-view orthographic SVG blueprint")
    p.add_argument("--expect-size", default="", help="Expected WxDxH size (e.g. 40x25x4)")
    p.add_argument("--tol", type=float, default=0.25, help="Allowed dimensional tolerance in chosen unit")
    p.add_argument("--min-volume", type=float, default=None)
    p.add_argument("--max-volume", type=float, default=None)
    p.add_argument("--max-components", type=int, default=None)
    p.add_argument("--strict-lint", action="store_true", help="Fail if sculta --critique reports any findings")
    p.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    args = p.parse_args()

    exp_size = None
    if args.expect_size:
        try:
            exp_size = parse_size(args.expect_size)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    code, summary = check_model(
        args.file,
        unit=args.unit,
        scene=args.scene,
        out_mesh=args.out,
        render_png=args.render,
        draw_svg=args.draw,
        expect_size=exp_size,
        tol=args.tol,
        min_volume=args.min_volume,
        max_volume=args.max_volume,
        max_components=args.max_components,
        strict_lint=args.strict_lint,
        part_name=args.part,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
    elif code == 2:
        print(summary.get("error", "Not checked"), file=sys.stderr)
    elif code == 0:
        parts_txt = ", ".join(f"{k} {v['size']} ({v['tris']} tris, WT)" for k, v in summary["parts"].items())
        print(f"CAD PASS ({summary['unit']}, {summary['elapsed_ms']}ms): {parts_txt}")
    else:
        err = summary.get("error") or "\n".join(summary.get("problems", []))
        print(f"CAD FAIL:\n{err}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
