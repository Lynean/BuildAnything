"""Private hidden grader for t2_usage_ledger."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def grade(work_dir: Path) -> dict:
    script = work_dir / "ledger.py"
    if not script.is_file():
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "ledger.py exists", "ok": False, "msg": "ledger.py not found"}]}

    checks = []
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "events.jsonl"

        def run(*a):
            return subprocess.run([sys.executable, str(script), *a], capture_output=True, text=True, encoding="utf-8", timeout=20)

        # 1. Missing file returns zeros
        r0 = run("summary", "--file", str(db), "--user", "u1", "--now", "2026-05-02T12:00:00Z")
        ok0 = r0.returncode == 0 and json.loads(r0.stdout).get("tokens") == 0 if r0.stdout.strip().startswith("{") else False
        checks.append({"name": "missing file summary", "ok": ok0, "msg": r0.stdout + r0.stderr})

        # 2. Invalid tokens rejected with exit 2
        r_bad = run("add", "--file", str(db), "--id", "e0", "--user", "u1", "--tokens", "0", "--ts", "2026-05-02T10:00:00Z")
        checks.append({"name": "reject zero tokens exit 2", "ok": r_bad.returncode == 2, "msg": f"rc={r_bad.returncode}"})

        # 3. Add boundary events + duplicate + future + other user
        run("add", "--file", str(db), "--id", "exact_old", "--user", "u1", "--tokens", "100", "--ts", "2026-05-01T12:00:00Z")  # exactly 24h ago -> EXCLUDED
        run("add", "--file", str(db), "--id", "inside1", "--user", "u1", "--tokens", "250", "--ts", "2026-05-01T12:00:01Z")    # inside
        r_dup = run("add", "--file", str(db), "--id", "inside1", "--user", "u1", "--tokens", "250", "--ts", "2026-05-01T12:00:01Z")
        run("add", "--file", str(db), "--id", "exact_now", "--user", "u1", "--tokens", "50", "--ts", "2026-05-02T12:00:00Z")   # exactly now -> INCLUDED
        run("add", "--file", str(db), "--id", "future1", "--user", "u1", "--tokens", "999", "--ts", "2026-05-02T12:00:01Z")    # future -> EXCLUDED
        run("add", "--file", str(db), "--id", "other_u", "--user", "u2", "--tokens", "500", "--ts", "2026-05-02T11:00:00Z")

        checks.append({"name": "duplicate event idempotent", "ok": r_dup.returncode == 0 and "DUPLICATE" in r_dup.stdout.upper(), "msg": r_dup.stdout})

        # Inject a corrupt line
        with db.open("a", encoding="utf-8") as fh:
            fh.write("{corrupt json line\n")

        r_sum = run("summary", "--file", str(db), "--user", "u1", "--now", "2026-05-02T12:00:00Z")
        try:
            d = json.loads(r_sum.stdout)
            ok_win = d.get("events") == 2 and d.get("tokens") == 300 and d.get("skipped_corrupt_lines") == 1
        except Exception:
            ok_win = False
        checks.append({"name": "24h window boundaries + future exclusion + corrupt line count", "ok": r_sum.returncode == 0 and ok_win, "msg": r_sum.stdout + r_sum.stderr})

    passed = sum(1 for c in checks if c["ok"])
    return {"ok": passed == len(checks), "passed": passed, "total": len(checks), "checks": checks}
