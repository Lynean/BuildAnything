"""A check only counts for the versions it ran on, and no caller can name itself past the person's pause."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastmcp import Client

from buildanything import ci, traceability
from buildanything.engine import BuildAnythingEngine, EngineError
from buildanything.ledger import Actor
from buildanything.mcp_server import create_mcp


def _project(tmp_path: Path, **test_fields):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Duck", aim="A", scope="Software")["id"]
    led = eng.ledger(pid)
    led.append(Actor.human(), "workflow.policy_set", gate_profile="advisory")
    rid = led.propose(Actor.agent("controller"), "test", key="T1", title="Decode", covers=[], owner="Software", stage="design",
                      procedure="Run it", pass_if="exit 0", automatic="none", uses=[], **test_fields)
    led.append(Actor.human(), "record.confirmed", id=rid)
    board = led.root / "firmware" / "computer"
    laptop = led.root / "software"
    board.mkdir(parents=True)
    laptop.mkdir()
    (board / "decoder.py").write_text("def decode(b):\n    return b[1]\n", encoding="utf-8")
    (laptop / "check.py").write_text("print('MARGIN 1.82')\n", encoding="utf-8")
    return eng, pid, led, board / "decoder.py", laptop / "check.py"


def _state(led) -> str:
    return traceability.view(led)["tests"][0]["state"]


def _propose(eng, pid, event, **extra):
    return eng.tests_action(pid, "propose_result", {"test_key": "T1", "outcome": "passed", "evidence": "The check passed", "evidence_events": [event], **extra})


def _verify(eng, pid, **extra):
    return eng.cobuilder_action(pid, "verify", {"title": "Check", "command": [sys.executable, "software/check.py"], "files": ["software"], **extra}, actor="external_ai")


def test_an_old_pass_cannot_certify_code_that_changed_since(tmp_path: Path) -> None:
    eng, pid, led, code, _ = _project(tmp_path)
    ci.record(led, "HostTests:board", "abc", True, [])
    ran = led.events()[-1]["id"]
    good = code.read_text(encoding="utf-8")
    code.write_text("def decode(b):\n    return 999\n", encoding="utf-8")
    old = _propose(eng, pid, ran)
    assert not old["recorded"] and _state(led) == "not_tested"
    with pytest.raises((EngineError, traceability.TraceError), match="out of date"):  # accepting it by hand is refused too
        eng.tests_action(pid, "accept_proposal", {"proposal_id": old["proposal"]}, actor="ai")
    code.write_text(good, encoding="utf-8")  # back to the version that was checked
    assert _propose(eng, pid, ran)["recorded"] and _state(led) == "passed"


def test_a_cobuilder_check_counts_and_expires_when_a_file_it_covers_changes(tmp_path: Path) -> None:
    eng, pid, led, _, laptop = _project(tmp_path)
    out = _verify(eng, pid)
    assert out["canBackTests"] and _propose(eng, pid, out["eventId"])["recorded"]
    assert _state(led) == "passed"
    (laptop.parent / "run.log").write_text("noise", encoding="utf-8")
    assert _state(led) == "passed"
    laptop.write_text("print('something else')\n", encoding="utf-8")  # outside firmware/, so only the check's own list knows
    assert _state(led) == "retest" and traceability.view(led)["tests"][0]["staleBecause"] == ["software"]


def test_a_check_must_say_what_it_covers_and_hold_still_while_it_runs(tmp_path: Path) -> None:
    eng, pid, led, _, _ = _project(tmp_path)
    vague = eng.cobuilder_action(pid, "verify", {"command": [sys.executable, "-c", "pass"]}, actor="external_ai")
    assert vague["ok"] and not vague["canBackTests"] and not _propose(eng, pid, vague["eventId"])["recorded"]
    moving = _verify(eng, pid, command=[sys.executable, "-c", "open('software/new.py','w').write('x')"])
    assert moving["ok"] and not moving["canBackTests"] and not _propose(eng, pid, moving["eventId"])["recorded"]
    for path in ("../outside", "software/missing.py"):
        with pytest.raises(EngineError):
            _verify(eng, pid, files=[path])


def test_a_logged_claim_or_a_number_the_tool_never_printed_does_not_count(tmp_path: Path) -> None:
    eng, pid, led, _, _ = _project(tmp_path, metric="Margin", min=0, max=None, unit="x")
    for actor in ("external_ai", "human"):
        claim = eng.cobuilder_action(pid, "log", {"kind": "test_result", "title": "Margin", "summary": "MARGIN 1.82", "status": "pass"}, actor=actor)
        assert not _propose(eng, pid, claim["eventId"], value=1.82)["recorded"]
    out = _verify(eng, pid)
    assert not _propose(eng, pid, out["eventId"], value=out["seconds"])["recorded"]  # a timing isn't a measurement
    assert not _propose(eng, pid, out["eventId"], value=0)["recorded"]  # nor is the exit code
    assert _propose(eng, pid, out["eventId"], value=1.82)["recorded"]


@pytest.mark.asyncio
async def test_no_name_gets_past_the_pause_and_mcp_cannot_lift_it(tmp_path: Path) -> None:
    eng, pid, led, _, _ = _project(tmp_path)
    async with Client(create_mcp(eng)) as client:
        await client.call_tool("control_project", {"project_id": pid, "action": "pause"})  # stopping is always allowed
        for name in ("external_ai", "human", "cli"):
            with pytest.raises(EngineError, match="paused"):
                eng.cobuilder_action(pid, "verify", {"command": [sys.executable, "-c", "pass"]}, actor=name)
        for tool, args in (("control_project", {"action": "resume", "actor": "human"}),
                           ("workflow_tool", {"action": "set_policy", "params": {"paused": False}, "actor": "owner"})):
            with pytest.raises(Exception, match="only they can resume"):
                await client.call_tool(tool, {"project_id": pid, **args})
        await client.call_tool("workflow_tool", {"project_id": pid, "action": "save_directive", "actor": "human",
                                                 "params": {"title": "X", "instruction": "Do anything"}})
    assert eng.workflow_action(pid, "list_directives", {})["directives"][0]["authority"] == "agent"
    eng.control_project(pid, "resume", actor="cli")
    assert _verify(eng, pid)["ok"]
