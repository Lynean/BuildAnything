"""Private hidden grader for t1_bill_tracker (uses real headless browse.mjs)."""
import subprocess
import tempfile
from pathlib import Path

BROWSE_MJS = Path(__file__).resolve().parents[3] / "buildanything" / "scripts" / "browse.mjs"


def grade(work_dir: Path) -> dict:
    checks = []
    html = work_dir / "index.html"
    if not html.is_file():
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "index.html exists", "ok": False, "msg": "index.html not found"}]}

    steps = r"""
see("No bills yet");
// Invalid input rejected
await fill("#billName", "Bad");
await fill("#billAmount", "-5");
await fill("#billDate", "2025-01-31");
await click("Add Bill");
gone("$ -5");
// Add Jan 31 monthly bill
await fill("#billName", "Rent");
await fill("#billAmount", "1200");
await fill("#billDate", "2025-01-31");
await fill("#billCycle", "monthly");
await click("Add Bill");
see("Rent");
see("1200.00");
see("2025-01-31");
// Mark paid -> must clamp to 2025-02-28, NOT March!
await click("Mark Paid");
see("2025-02-28");
gone("2025-03");
// Undo -> back to 2025-01-31
await click("Undo");
see("2025-01-31");
// Mark paid again then reload page
await click("Mark Paid");
see("2025-02-28");
// reopen
see("Rent");
see("2025-02-28");
// Delete then Undo
await click("Delete");
see("No bills yet");
await click("Undo");
see("Rent");
"""
    with tempfile.TemporaryDirectory() as td:
        sf = Path(td) / "steps.js"
        sf.write_text(steps, encoding="utf-8")
        done = subprocess.run(["node", str(BROWSE_MJS), str(html), str(sf)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    ok = done.returncode == 0
    checks.append({"name": "headless phone walkthrough + date clamping + undo + reopen", "ok": ok, "msg": (done.stdout + done.stderr).strip()[:400]})
    passed = sum(1 for c in checks if c["ok"])
    return {"ok": passed == len(checks), "passed": passed, "total": len(checks), "checks": checks}
