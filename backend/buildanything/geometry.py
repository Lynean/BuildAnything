"""Free, tool-independent checks and parametric CadQuery modeling for STEP/STL parts."""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from itertools import combinations
from pathlib import Path
from typing import Any

ALLOWED_CAD_IMPORTS = {"cadquery", "math", "numpy"}
FORBIDDEN_CAD_CALLS = {"open", "exec", "eval", "compile", "__import__", "input", "breakpoint", "getattr", "setattr", "delattr", "globals", "locals", "vars"}
FORBIDDEN_CAD_ATTRS = {"__subclasses__", "__globals__", "__builtins__", "__import__", "__code__", "__class__", "__bases__", "__mro__", "system", "popen", "remove", "unlink", "rmdir"}


def _load(path: Path):
    import cadquery as cq

    return cq.importers.importStep(str(path)).val()


def measure(path: Path) -> dict[str, Any]:
    shape = _load(path)
    box = shape.BoundingBox()
    holes: dict[str, int] = {}
    for face in shape.Faces():
        if face.geomType() == "CYLINDER":
            radius = face.radius() if callable(getattr(face, "radius", None)) else face.radius
            key = f"{radius * 2:.2f}"
            holes[key] = holes.get(key, 0) + 1
    return {"sizeMm": sorted(round(v, 3) for v in (box.xlen, box.ylen, box.zlen)), "volumeCm3": round(shape.Volume() / 1000, 4), "valid": bool(shape.isValid()), "cylinders": holes}


def clearance(files: dict[str, Path], min_gap_mm: float = 0.2) -> list[dict[str, Any]]:
    """Smallest gap between each pair. Parts must be exported in assembly coordinates."""
    shapes = {name: _load(path) for name, path in files.items()}
    out = []
    for a, b in combinations(sorted(shapes), 2):
        gap = shapes[a].distance(shapes[b])
        out.append({"a": a, "b": b, "gapMm": round(gap, 3), "status": "clash" if gap <= 0 else "tight" if gap < min_gap_mm else "ok"})
    return sorted(out, key=lambda r: r["gapMm"])


def check_cad_script(script: str) -> str | None:
    """Static safety check for Mechanical's CadQuery script: geometry math only, no IO or OS access."""
    if len(script) > 120_000:
        return "Keep the CadQuery script under 120,000 characters."
    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        return f"Syntax error on line {exc.lineno}: {exc.msg}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_CAD_IMPORTS:
                    return f"Import '{alias.name}' is not allowed in CAD scripts; use cadquery, math or numpy."
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.level or mod not in ALLOWED_CAD_IMPORTS:
                return f"Import from '{node.module}' is not allowed in CAD scripts; use cadquery, math or numpy."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CAD_CALLS:
            return f"Calling '{node.func.id}' is not allowed in CAD scripts."
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_CAD_ATTRS:
            return f"Attribute '{node.attr}' is not allowed in CAD scripts."
    return None


_CAD_RUNNER = r'''
import json, math, os, sys
from pathlib import Path
import cadquery as cq

script_path = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
allowed = set(json.loads(sys.argv[3]))

ns = {"cq": cq, "cadquery": cq, "math": math, "parts": {}}
code = script_path.read_text(encoding="utf-8")
exec(compile(code, str(script_path), "exec"), ns)

raw_parts = ns.get("parts")
if not isinstance(raw_parts, dict) or not raw_parts:
    print(json.dumps({"error": "The script must populate a non-empty dict named `parts` mapping part numbers (such as 'M-01') to CadQuery Workplane or Shape objects."}))
    sys.exit(0)

out_dir.mkdir(parents=True, exist_ok=True)
built = {}
unknown = []
shapes = {}
assy = cq.Assembly()

for key, obj in raw_parts.items():
    num = str(key).strip()
    if allowed and num not in allowed:
        unknown.append(num)
        continue
    shape = obj.val() if hasattr(obj, "val") else obj
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in num)
    step_path = out_dir / f"{safe}.step"
    stl_path = out_dir / f"{safe}.stl"
    cq.exporters.export(shape, str(step_path))
    cq.exporters.export(shape, str(stl_path))
    box = shape.BoundingBox()
    valid = bool(shape.isValid())
    vol = round(float(shape.Volume()) / 1000.0, 4)
    size = sorted(round(float(v), 3) for v in (box.xlen, box.ylen, box.zlen))
    built[num] = {
        "step": f"mechanics/cad/{step_path.name}",
        "stl": f"mechanics/cad/{stl_path.name}",
        "sizeMm": size,
        "bboxMm": [round(float(box.xmin), 2), round(float(box.ymin), 2), round(float(box.zmin), 2), round(float(box.xmax), 2), round(float(box.ymax), 2), round(float(box.zmax), 2)],
        "volumeCm3": vol,
        "valid": valid,
    }
    shapes[num] = shape
    assy.add(shape, name=num)

if shapes:
    assy.save(str(out_dir / "assembly.step"))
    compound = cq.Compound.makeCompound(list(shapes.values()))
    cq.exporters.export(compound, str(out_dir / "assembly.stl"))

pairs = []
names = sorted(shapes)
for i in range(len(names)):
    for j in range(i + 1, len(names)):
        a, b = names[i], names[j]
        gap = round(float(shapes[a].distance(shapes[b])), 3)
        pairs.append({"a": a, "b": b, "gapMm": gap, "status": "clash" if gap <= 0 else "tight" if gap < 0.2 else "ok"})
pairs.sort(key=lambda r: r["gapMm"])

print(json.dumps({
    "ok": True,
    "built": built,
    "unknown": unknown,
    "assembly": {"step": "mechanics/cad/assembly.step", "stl": "mechanics/cad/assembly.stl"} if shapes else None,
    "clashes": [p for p in pairs if p["status"] == "clash"][:25],
    "tight": [p for p in pairs if p["status"] == "tight"][:25],
    "pair_count": len(pairs),
}))
'''


def build_cad_models(project_root: Path, script: str, allowed_parts: set[str], timeout: int = 120) -> dict[str, Any]:
    """Run a checked CadQuery script in a clean subprocess to export STEP/STL models and measure clearances."""
    from .connectors import clean_environment

    bad = check_cad_script(script)
    if bad:
        return {"error": bad}
    out_dir = project_root / "mechanics" / "cad"
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ba_cad_") as tmp:
        script_file = Path(tmp) / "model.py"
        runner_file = Path(tmp) / "runner.py"
        script_file.write_text(script, encoding="utf-8")
        runner_file.write_text(_CAD_RUNNER, encoding="utf-8")
        try:
            done = subprocess.run(
                [sys.executable, str(runner_file), str(script_file), str(out_dir), json.dumps(sorted(allowed_parts))],
                capture_output=True, text=True, timeout=timeout, env=clean_environment(),
            )
        except subprocess.TimeoutExpired:
            return {"error": f"CadQuery script timed out after {timeout} s. Simplify fillets or split into fewer parts."}
        except OSError as exc:
            return {"error": f"Could not run CadQuery ({type(exc).__name__})."}
        if done.returncode != 0:
            err = (done.stderr or done.stdout or "").strip()
            return {"error": f"CadQuery script failed: {err[-1200:]}"}
        lines = [ln for ln in (done.stdout or "").splitlines() if ln.strip()]
        if not lines:
            return {"error": "CadQuery script produced no output."}
        try:
            result = json.loads(lines[-1])
        except ValueError:
            return {"error": f"Unexpected CadQuery output: {lines[-1][:400]}"}
        if result.get("ok"):
            (out_dir / "model_cadquery.py").write_text(script, encoding="utf-8")
        return result
