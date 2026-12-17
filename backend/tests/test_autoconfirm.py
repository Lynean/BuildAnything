"""Records a deterministic check verified confirm themselves under the advisory/rapid profiles, and only those."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from buildanything import autoconfirm
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, LedgerError

ELECTRICAL = Actor.agent("electrical")
SHEET = Actor.agent("datasheet")


def _project(tmp_path: Path, profile: str):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="A desk lamp", scope="Electrical")["id"]
    led = eng.ledger(pid)
    led.append(Actor.human(), "workflow.policy_set", gate_profile=profile)
    part = led.propose(ELECTRICAL, "component", part_number="AP2112K-3.3", role="3.3 V regulator")
    fuse = led.propose(ELECTRICAL, "component", part_number="1206L050 fuse", role="battery protection fuse")
    tbd = led.propose(ELECTRICAL, "component", part_number="TBD", role="LED driver")
    on_page = led.propose(SHEET, "parameter", component=part, kind="other", label="Output current", max=600.0, value_on_page=True)
    guessed = led.propose(SHEET, "parameter", component=part, kind="other", label="Dropout", max=0.4)
    return eng, pid, led, dict(part=part, fuse=fuse, tbd=tbd, on_page=on_page, guessed=guessed)


def test_advisory_confirms_only_verified_records_and_says_why(tmp_path: Path) -> None:
    eng, pid, led, ids = _project(tmp_path, "advisory")
    done = {d["id"] for d in autoconfirm.sweep(led)}
    assert ids["part"] in done and ids["fuse"] not in done and ids["tbd"] not in done
    state = led.state()
    assert state.records[ids["on_page"]]["status"] == "confirmed"
    assert state.records[ids["guessed"]]["status"] == "proposed"
    inbox = asyncio.run(eng.inbox_action(pid))
    assert {a["id"] for a in inbox["autoConfirmed"]} >= {ids["part"]}
    undo = asyncio.run(eng.inbox_action(pid, "decide", {"decisions": [{"id": ids["part"], "decision": "undo"}]}))
    assert undo["ok"] == 1 and led.state().records[ids["part"]]["status"] == "rejected"


def test_strict_or_paused_projects_confirm_nothing_and_the_ledger_refuses_a_forged_one(tmp_path: Path) -> None:
    _eng, _pid, led, ids = _project(tmp_path, "strict")
    assert autoconfirm.sweep(led) == []
    with pytest.raises(LedgerError):
        led.append(Actor.delegated("autoconfirm"), "record.confirmed", id=ids["part"], auto=True, why="forged")
    led.append(Actor.human(), "workflow.policy_set", gate_profile="rapid")
    with pytest.raises(LedgerError):  # still vague: the ledger re-checks, whatever the caller claims
        led.append(Actor.delegated("autoconfirm"), "record.confirmed", id=ids["tbd"], auto=True, why="forged")
    led.append(Actor.human(), "hq.paused", paused=True)
    assert autoconfirm.sweep(led) == []
    led.append(Actor.human(), "hq.paused", paused=False)
    led.append(Actor.human(), "workflow.policy_set", auto_confirm_verified=False)
    assert autoconfirm.sweep(led) == []


def test_a_message_is_accepted_once_the_receiving_code_reads_it(tmp_path: Path) -> None:
    from buildanything import interfaces as itf
    from test_phase4 import telemetry

    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Hub", aim="A", scope="Electrical")["id"]
    led = eng.ledger(pid)
    led.append(Actor.human(), "workflow.policy_set", gate_profile="advisory")
    itf.save_packet(led, telemetry(), Actor.human())
    itf.regenerate(led.root, led.state())
    assert autoconfirm.ack_sweep(led) == []  # hub has no code that reads it yet
    with pytest.raises(LedgerError):
        led.append(Actor.delegated("autoconfirm"), "packet.acked", name="TELEMETRY", consumer="hub", major=1, auto=True)
    hub = led.root / "firmware" / "hub"
    hub.mkdir(parents=True)
    (hub / "main.cpp").write_text('#include "ba_packets.h"\nvoid on_rx(const uint8_t* b, size_t n) { ba_telemetry_t t; ba_telemetry_decode(b, n, &t); }\n')
    itf.regenerate(led.root, led.state())
    assert [a["consumer"] for a in autoconfirm.ack_sweep(led)] == ["hub"] and "hub" in led.state().packets["TELEMETRY"]["acks"]


def test_owned_spend_shows_beside_the_parts_budget(tmp_path: Path) -> None:
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Duck", aim="A", scope="Mechanical")["id"]
    eng.procurement_action(pid, "set_budget", {"kind": "cost", "limit": 60})
    eng.procurement_action(pid, "set_budget", {"kind": "owned_cost", "usd": 156})
    money = eng.procurement_action(pid, "summary")["money"]
    assert money["partsBudget"] == 60 and money["ownedCost"] == 156 and money["allIn"] == 156 + money["toBuyTotal"]


def test_a_short_series_name_matches_only_with_the_maker_named(tmp_path: Path) -> None:
    from buildanything.datasheets import part_matches

    assert part_matches("E-Switch ST4SP2DT1S1", ["E-SWITCH ST4 Series slide switches"])
    assert not part_matches("E-Switch ST4SP2DT1S1", ["Another maker ST4 series"]) and not part_matches("ST4SP2DT1S1", ["E-SWITCH ST4 Series"])


def _design_test(led, **fields):
    rid = led.propose(Actor.agent("controller"), "test", key=fields.pop("key"), title="Check", covers=[], owner="Software", stage=fields.pop("stage", "design"),
                      procedure="Run it", pass_if="exit 0", automatic="none", uses=[], **fields)
    led.append(Actor.human(), "record.confirmed", id=rid)
    return rid


def test_a_design_result_backed_by_tool_output_records_itself(tmp_path: Path) -> None:
    from buildanything import ci, evidence

    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Duck", aim="A", scope="Software")["id"]
    led = eng.ledger(pid)
    led.append(Actor.human(), "workflow.policy_set", gate_profile="advisory")
    _design_test(led, key="T1")
    _design_test(led, key="T2", metric="Margin", min=1.5, max=None, unit="x")
    _design_test(led, key="T9", stage="after_build")
    ci.record(led, "HostTests:board", "abc", True, [])
    passed = [e for e in led.events() if e["kind"] == "ci.result"][-1]["id"]
    measured = led.append(Actor.system("connections"), "conn.write_result", request="r", ok=True, status="mcp", summary="MARGIN 1.82 at ankle", versions=evidence.stamp(led))["id"]
    claim = led.append(Actor.agent("software"), "dept.message", department="Software", role="agent", text="T1 passed, trust me")["id"]

    first = eng.tests_action(pid, "propose_result", {"test_key": "T1", "outcome": "passed", "evidence": "Host tests all pass", "evidence_events": [passed]})
    margin = eng.tests_action(pid, "propose_result", {"test_key": "T2", "value": 1.82, "evidence": "CAD study output", "evidence_events": [measured]})
    invented = eng.tests_action(pid, "propose_result", {"test_key": "T2", "value": 2.5, "evidence": "Rounded up a bit", "evidence_events": [measured]})
    words = eng.tests_action(pid, "propose_result", {"test_key": "T1", "outcome": "passed", "evidence": "The agent said so", "evidence_events": [claim]})
    built = eng.tests_action(pid, "propose_result", {"test_key": "T9", "outcome": "passed", "evidence": "Host tests all pass", "evidence_events": [passed]})
    assert first["recorded"] and first["outcome"] == "passed" and margin["recorded"] and margin["outcome"] == "passed"
    assert not invented["recorded"] and not words["recorded"] and not built["recorded"]
    with pytest.raises(LedgerError):  # the ledger re-checks; a forged automatic result is refused
        led.append(Actor.delegated("autoconfirm"), "test.result", test="x", value=None, outcome="passed", evidence="forged", auto=True)
