"""An outside AI can take a requirement from plan to proven through the command line, with no model call."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from buildanything import traceability
from buildanything.engine import BuildAnythingEngine, EngineError
from buildanything.ledger import Actor

R1 = {"key": "R1", "text": "Two claps toggle the lamp", "verification": "Feed clap timings", "person_said": "toggle with two claps", "proof_needed": "software"}
T1 = {"covers": ["R1"], "title": "Two claps toggle", "owner": "Software", "procedure": "Run check.py", "pass_if": "exit 0", "stage": "design", "proof": "software"}


def _project(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="A lamp I can toggle with two claps", scope="Software", gate_profile="advisory")["id"]
    return eng, pid, eng.ledger(pid)


def test_plan_to_proven_to_retest_from_the_command_line(tmp_path: Path) -> None:
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, "BUILDANYTHING_MENTOR_LOCAL_ONLY": "1", "PYTHONIOENCODING": "utf-8"}

    def cli(*args: str, params: dict | None = None):
        extra = []
        if params is not None:
            (tmp_path / "params.json").write_text(json.dumps(params), encoding="utf-8")
            extra = ["--params", f"@{tmp_path / 'params.json'}"]
        done = subprocess.run([sys.executable, "-m", "buildanything.cli", "--data-dir", str(tmp_path / "data"), *args, *extra],
                              cwd=backend, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert done.returncode == 0, done.stderr + done.stdout
        return json.loads(done.stdout)

    (tmp_path / "data").mkdir()
    pid = cli("create", "--name", "Lamp", "--aim", "A lamp I can toggle with two claps", "--gate-profile", "advisory")["id"]
    root = Path(cli("cobuilder", pid, "context")["rootPath"])
    (root / "software").mkdir()
    (root / "software" / "check.py").write_text("assert 2 + 2 == 4\n", encoding="utf-8")
    plan = cli("cobuilder", pid, "plan", params={"requirements": [R1], "tests": [T1]})
    assert plan["withoutTest"] == []
    cli("confirm", pid, "--ids", ",".join(f["id"] for f in plan["filed"]))
    check = cli("cobuilder", pid, "verify", params={"title": "Claps", "command": [sys.executable, "software/check.py"], "files": ["software"], "mistakes": [{"file": "software/check.py", "old": "2 + 2", "new": n} for n in ("2 + 3", "2 + 2 + 5", "2 + 2 - 5")]})
    result = cli("tests", pid, "propose_result", params={"test_key": "T1", "outcome": "passed", "evidence": "check.py passed", "evidence_events": [check["eventId"]]})
    assert result["recorded"]
    assert cli("tests", pid, "summary")["rows"][0]["status"] == "proven"
    (root / "software" / "check.py").write_text("print('changed')\n", encoding="utf-8")
    assert cli("tests", pid, "summary")["rows"][0]["status"] == "retest"


def test_a_bad_plan_files_nothing_and_says_why(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    before = len(led.events())
    bad = [({"requirements": [R1], "tests": [{**T1, "covers": ["R9"]}]}, "unknown requirement R9"),
           ({"requirements": [R1], "tests": [{**T1, "metric": "Latency"}]}, "needs a limit"),
           ({"requirements": [R1], "tests": [{**T1, "uses": ["GHOST-1"]}]}, "GHOST-1"),
           ({"requirements": [R1], "tests": [{**T1, "covers": []}]}, "at least one requirement"),
           ({"requirements": [R1], "tests": [{"title": "Half a test"}]}, "isn't filled in"),
           ({"requirements": [{**R1, "person_said": ""}]}, "added_because"),
           ({"requirements": [R1, R1]}, "already exists"),
           ({}, "Give requirements")]
    for params, why in bad:
        with pytest.raises(EngineError, match=why):
            eng.cobuilder_action(pid, "plan", params, actor="external_ai")
    assert len(led.events()) == before


def test_quotes_are_checked_plans_wait_for_confirmation_and_pause_applies(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    out = eng.cobuilder_action(pid, "plan", {"requirements": [R1, {**R1, "key": "R2", "person_said": "make it waterproof"}], "tests": [T1]})
    assert out["withoutTest"] == ["R2"]
    r1, r2 = led.state().of_type("requirement")
    assert r1["status"] == "proposed" and r1["fields"]["person_said"] == "toggle with two claps"
    assert r2["fields"]["person_said"] == "" and "waterproof" in r2["fields"]["added_because"]  # never shown as a verified quote
    assert traceability.view(led)["rows"] == []  # nothing counts until confirmed
    more = eng.cobuilder_action(pid, "plan", {"tests": [{**T1, "covers": ["R2"]}]})
    assert more["withoutTest"] == [] and more["filed"][0]["key"] == "T2"
    led.append(Actor.human(), "hq.paused", paused=True)
    with pytest.raises(EngineError, match="paused"):
        eng.cobuilder_action(pid, "plan", {"tests": [T1]})


def test_tasks_are_checked_then_filed_in_order(tmp_path: Path) -> None:
    import pytest

    from buildanything.engine import BuildAnythingEngine, EngineError

    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="Clap to toggle", scope="Software", gate_profile="advisory")["id"]
    led = eng.ledger(pid)
    a, b = {"key": "A", "department": "Software", "title": "Write it"}, {"key": "B", "department": "Software", "title": "Test it", "depends_on": ["A"]}
    before = len(led.events())
    for tasks, why in [([a, a], "twice"), ([b], "unknown task A"), ([{**a, "depends_on": ["B"]}, b], "circle"), ([{**a, "department": "Catering"}], "team"), ([{"key": "A"}], "needs key")]:
        with pytest.raises(EngineError, match=why):
            eng.cobuilder_action(pid, "plan", {"tasks": tasks})
    assert len(led.events()) == before
    filed = eng.cobuilder_action(pid, "plan", {"tasks": [b, a]})["filed"]
    eng.confirm_records(pid, ids=[f["id"] for f in filed], actor="cli")
    assert {t["fields"]["key"]: t["fields"]["start_week"] for t in led.state().of_type("task", "confirmed")} == {"A": 0, "B": 1}
