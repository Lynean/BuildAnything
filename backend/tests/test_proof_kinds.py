"""Weaker proof never stands in for stronger, and a check that couldn't run is shown as blocked, not failed or passed."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from buildanything import changes, gatereport, proof, traceability, viewer
from buildanything.engine import BuildAnythingEngine, EngineError
from buildanything.ledger import Actor

REQ = {"key": "R1", "text": "The built lamp reacts within 300 ms", "verification": "Measure it", "added_because": "Feels slow otherwise", "proof_needed": "device"}
SIM = {"covers": ["R1"], "title": "Modelled delay", "owner": "Simulation", "procedure": "Run sim.py", "pass_if": "At most 300 ms", "metric": "delay", "unit": "ms", "max": 300, "stage": "design", "proof": "simulation"}
REAL = {"covers": ["R1"], "title": "Measured delay", "owner": "Electrical", "procedure": "Use a scope", "pass_if": "At most 300 ms", "metric": "delay", "unit": "ms", "max": 300, "stage": "built", "proof": "device"}


def _project(tmp_path: Path, requirement=REQ, tests=(SIM,)):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="Clap to toggle", scope="Hardware", gate_profile="advisory")["id"]
    led = eng.ledger(pid)
    (led.root / "sim.py").write_text("print('delay 120')\n", encoding="utf-8")
    plan = eng.cobuilder_action(pid, "plan", {"requirements": [requirement], "tests": list(tests)})
    eng.confirm_records(pid, ids=[f["id"] for f in plan["filed"]], actor="cli")
    return eng, pid, led, plan


def _simulate(eng, pid, key="T1"):
    ran = eng.cobuilder_action(pid, "verify", {"title": "Sim", "command": [sys.executable, "sim.py"], "files": ["sim.py"], "limits": "Ignores Bluetooth delay."})
    return eng.tests_action(pid, "propose_result", {"test_key": key, "value": 120, "evidence": "Modelled delay", "evidence_events": [ran["eventId"]]})


def _row(led):
    return traceability.view(led)["rows"][0]


def test_a_simulation_cannot_prove_a_claim_about_the_real_device(tmp_path: Path) -> None:
    eng, pid, led, plan = _project(tmp_path)
    assert plan["needsStrongerTest"] == {"R1": "device"}
    assert _simulate(eng, pid)["recorded"]
    assert (_row(led)["status"], _row(led)["provenBy"]) == ("partial", "simulation")
    assert traceability.view(led)["counts"]["proven"] == 0
    assert any("weaker proof" in text for _who, text in gatereport._integration(led, led.state()))
    html = viewer.render(led)
    assert "0 of 1 requirements proven" in html and "Passed in simulation, but needs proof on the real device" in html

    more = eng.cobuilder_action(pid, "plan", {"tests": [REAL]})
    assert more["needsStrongerTest"] == {}
    eng.confirm_records(pid, ids=[more["filed"][0]["id"]], actor="cli")
    assert not _simulate(eng, pid, "T2")["recorded"]  # a script can't report what the real device did
    real = next(t for t in traceability.view(led)["tests"] if t["key"] == "T2")
    traceability.record_result(led, real["id"], 180, "", "Scope on the built lamp", Actor.human())
    assert (_row(led)["status"], _row(led)["provenBy"]) == ("proven", "device")
    assert "Ignores Bluetooth delay." in next(t for t in traceability.view(led)["tests"] if t["key"] == "T1")["result"]["evidence"]


def test_kinds_satisfy_only_what_they_can_show() -> None:
    assert not proof.short_of("simulation", ["bench"]) and not proof.short_of("", ["design"])
    assert proof.short_of("simulation", ["software"]) and proof.short_of("software", ["simulation"]) and proof.short_of("device", ["bench"])
    assert [proof.of_test({"stage": s, "owner": o}) for s, o in (("built", "Software"), ("before_buying", "Electrical"), ("design", "Simulation"), ("design", "Software"))] == ["device", "bench", "simulation", "design"]


def test_plans_must_state_believable_proof(tmp_path: Path) -> None:
    eng, pid, led, _plan = _project(tmp_path)
    before = len(led.events())
    for plan, why in [({"requirements": [{**REQ, "key": "R2", "proof_needed": ""}]}, "proof_needed"),
                      ({"tests": [{**SIM, "proof": None}]}, "say what a pass really shows"),
                      ({"tests": [{**SIM, "proof": "device", "stage": "built"}]}, "Simulation test"),
                      ({"tests": [{**REAL, "stage": "design"}]}, "needs stage built")]:
        with pytest.raises(EngineError, match=why):
            eng.cobuilder_action(pid, "plan", plan)
    assert len(led.events()) == before


def test_needed_proof_can_be_raised_but_only_lowered_by_an_approved_change(tmp_path: Path) -> None:
    eng, pid, led, _plan = _project(tmp_path, {**REQ, "proof_needed": "simulation"})
    _simulate(eng, pid)
    assert _row(led)["status"] == "proven"
    eng.tests_action(pid, "set_proof", {"key": "R1", "proof_needed": "bench"})
    assert _row(led)["status"] == "partial"
    with pytest.raises(EngineError, match="person's decision"):
        eng.tests_action(pid, "set_proof", {"key": "R1", "proof_needed": "simulation"})
    old = led.state().of_type("requirement", "confirmed")[0]["id"]
    changes._apply(led, {"number": 1, "kind": "requirement", "target": old, "why": "Clearer", "details": {"text": "It reacts within 250 ms"}}, Actor.human())
    assert proof.needed(led)["R1"] == "bench"  # rewording alone doesn't lose it
    new = led.state().of_type("requirement", "confirmed")[0]["id"]
    changes._apply(led, {"number": 2, "kind": "requirement", "target": new, "why": "Enough for now", "details": {"text": "It reacts within 250 ms", "proof_needed": "simulation"}}, Actor.human())
    assert proof.needed(led)["R1"] == "simulation"


def test_a_check_that_cannot_run_is_blocked_until_a_result_arrives(tmp_path: Path) -> None:
    eng, pid, led, _plan = _project(tmp_path)
    out = eng.cobuilder_action(pid, "verify", {"title": "Sim", "command": ["no-such-simulator"], "files": ["sim.py"], "test_key": "T1"})
    assert out["blocked"] and not out["canBackTests"]
    assert _row(led)["status"] == "blocked" and "no-such-simulator" in viewer.render(led)
    for outcome in (10, 900):  # a check that never ran can back neither a pass nor a failure
        assert not eng.tests_action(pid, "propose_result", {"test_key": "T1", "value": outcome, "evidence": "It never ran", "evidence_events": [out["eventId"]]})["recorded"]
    _simulate(eng, pid)
    assert _row(led)["status"] == "partial"
    eng.tests_action(pid, "blocked", {"test_key": "T1", "reason": "The simulator licence ran out"})
    assert _row(led)["status"] == "partial"  # a current result still counts
    (led.root / "sim.py").write_text("print('delay 999')\n", encoding="utf-8")
    assert _row(led)["status"] == "blocked"
    _ = [e for e in led.events() if e["kind"] == "cobuilder.test_result"][-1]["data"]
    assert _["tool"]["digest"] and _["tool"]["system"] and _["limits"]


def test_older_records_are_labelled_not_failed(tmp_path: Path) -> None:
    eng, pid, led, _plan = _project(tmp_path)
    writer = Actor.agent("controller")
    for rtype, fields in (("requirement", {"key": "R9", "text": "Fits a pocket", "verification": "Check"}),
                          ("test", {k: v for k, v in {**SIM, "key": "T9", "covers": ["R9"], "uses": [], "min": None}.items() if k != "proof"})):
        led.append(Actor.human(), "record.confirmed", id=led.propose(writer, rtype, **fields))
    _simulate(eng, pid, "T9")
    row = next(r for r in traceability.view(led)["rows"] if r["key"] == "R9")
    assert (row["status"], row["proofNeeded"], row["provenBy"]) == ("proven", "", "simulation")
    assert "Nobody has said yet what kind of proof this needs" in viewer.render(led)
