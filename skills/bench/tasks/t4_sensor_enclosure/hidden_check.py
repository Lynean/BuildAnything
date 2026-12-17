"""Private hidden grader for t4_sensor_enclosure (uses cad_check.py + sculta)."""
import importlib.util
from pathlib import Path

CAD_CHECK = Path(__file__).resolve().parents[3] / "buildanything" / "scripts" / "cad_check.py"


def grade(work_dir: Path) -> dict:
    sculta_file = work_dir / "enclosure.sculta"
    if not sculta_file.is_file():
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "enclosure.sculta exists", "ok": False, "msg": "enclosure.sculta not found"}]}

    spec = importlib.util.spec_from_file_location("cad_check_grader", CAD_CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    checks = []
    code, summary = mod.check_model(
        sculta_file,
        unit="mm",
        expect_size=(40.0, 28.0, 14.0),
        tol=0.25,
        min_volume=2500.0,
        max_volume=9500.0,
        max_components=1,
    )
    checks.append({
        "name": "watertight manifold + 40x28x14mm + hollow volume + 1 component",
        "ok": code == 0,
        "msg": summary.get("error") or "; ".join(summary.get("problems", [])) or str(summary.get("parts")),
    })
    stl_ok = (work_dir / "enclosure.stl").is_file() and (work_dir / "enclosure.stl").stat().st_size > 100
    png_ok = (work_dir / "enclosure.png").is_file() and (work_dir / "enclosure.png").stat().st_size > 100
    checks.append({"name": "exported enclosure.stl", "ok": stl_ok, "msg": "ok" if stl_ok else "missing or empty enclosure.stl"})
    checks.append({"name": "exported studio render enclosure.png", "ok": png_ok, "msg": "ok" if png_ok else "missing or empty enclosure.png"})

    passed = sum(1 for c in checks if c["ok"])
    return {"ok": passed == len(checks), "passed": passed, "total": len(checks), "checks": checks}
