"""The view command writes a readable, read-only state page, and later commands keep it current."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from buildanything import cli, viewer
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor

PLAN = {"requirements": [{"key": "R1", "text": "Toggle <b>fast</b>", "verification": "Time it", "added_because": "Feels slow otherwise", "proof_needed": "software"}],
        "tests": [{"covers": ["R1"], "title": "Toggle time", "owner": "Software", "procedure": "Run check.py", "pass_if": "exit 0", "stage": "design", "proof": "software"}]}


def _run(root: Path, *args: str) -> int:
    return cli.main(["--data-dir", str(root), *args])


def test_the_page_follows_a_requirement_from_waiting_to_proven_to_test_again(tmp_path: Path, capsys) -> None:
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="Clap to toggle", scope="Software", gate_profile="advisory")["id"]
    led = eng.ledger(pid)
    page = led.root / viewer.PAGE
    plan = eng.cobuilder_action(pid, "plan", PLAN)
    assert _run(tmp_path, "cobuilder", pid, "context") == 0 and not page.exists()  # nobody opened it, so nothing is written
    before = led.path.read_bytes()
    capsys.readouterr()
    assert _run(tmp_path, "view", "--no-open") == 0  # with no id it finds the latest project
    assert json.loads(capsys.readouterr().out)["project"] == pid and led.path.read_bytes() == before
    html = page.read_text(encoding="utf-8")
    assert "Agree or change" in html and "No agreed requirements yet" in html
    assert "&lt;b&gt;fast&lt;/b&gt;" in html and "<b>" not in html  # project text can't inject markup

    assert _run(tmp_path, "confirm", pid, "--ids", ",".join(f["id"] for f in plan["filed"])) == 0
    html = page.read_text(encoding="utf-8")
    assert "0 of 1 requirements proven" in html and "Not tested yet" in html and "Agree or change" not in html

    (led.root / "check.py").write_text("assert 2 + 2 == 4\n", encoding="utf-8")
    ran = eng.cobuilder_action(pid, "verify", {"title": "Timing", "command": [sys.executable, "check.py"], "files": ["check.py"], "mistakes": [{"file": "check.py", "old": "2 + 2", "new": n} for n in ("2 + 3", "2 + 2 + 5", "2 + 2 - 5")]})
    eng.tests_action(pid, "propose_result", {"test_key": "T1", "outcome": "passed", "evidence": "check.py passed", "evidence_events": [ran["eventId"]]})
    assert "1 of 1 requirements proven" in viewer.render(led) and "Proven by running the code" in viewer.render(led) and "Check passed: Timing" in viewer.render(led)
    (led.root / "check.py").write_text("print('new')\n", encoding="utf-8")
    led.append(Actor.human(), "hq.paused", paused=True)
    html = viewer.render(led)
    assert "Test again" in html and "check.py, which changed" in html and "Paused." in html
    assert "1 test again" in html and "Show " not in html
    many = [viewer._row("x", "warn", str(n)) for n in range(7)]
    assert "Show 2 more" in viewer._rows(many, "", "asks")
    assert "gradient" not in html and "box-shadow" not in html


def test_everyday_commands_do_not_load_the_model_library() -> None:
    code = "import sys, buildanything.cli; print([m for m in ('agents', 'openai', 'fastmcp') if m in sys.modules])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd=Path(__file__).resolve().parents[1])
    assert done.stdout.strip() == "[]", done.stderr
