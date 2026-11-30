"""Tests for the headless BuildAnythingEngine and Autopilot automation runner."""
from __future__ import annotations

import pytest

from buildanything import agents as ag, autopilot, changes, designneeds, gates, headquarters as hq, traceability
from buildanything.citations import Paper
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, Ledger

QUOTE = "Wings with independent drive produce stable hover at low speed."


class FakePapers:
    def search(self, query):
        return [Paper(id="1", title="Hover Study", url="https://example.org/p1", text=QUOTE)]

    def get(self, paper_id):
        return Paper(id="1", title="Hover Study", url="https://example.org/p1", text=QUOTE)


class ScriptedGateway:
    """Offline gateway driving concept -> research -> plan -> verify (with finding fix loop) cleanly."""

    def __init__(self, raise_finding_once: bool = True):
        self.calls: list[str] = []
        self.raise_finding_once = raise_finding_once
        self.verify_runs = 0

    async def run(self, *, agent, values, output_type=str, tools=(), **_):
        self.calls.append(agent)
        if agent == "concept":
            return ag.ConceptOut(
                reply="Draft concept ready.",
                summary="A compact controller module with verified specs.",
                decisions=["Use a 5 V regulated controller"],
                open_questions=["Preferred budget?"] if not values.get("message") else [],
            )
        if agent == "research":
            for tool in tools:
                if callable(tool):
                    tool("wings")
            return ag.ResearchOut(claims=[ag.ClaimOut(paper_id="1", statement="Independent drive stabilizes hover.", quote=QUOTE, applicability="Applies.")])
        if agent == "controller":
            return ag.PlanOut(
                requirements=[ag.RequirementOut(key="R1", text="Hold target angle within 2 degrees.", verification="Measured in simulation.")],
                tasks=[ag.TaskOut(key="T1", department="Software", title="Write control loop", weeks=1, depends_on=[])],
            )
        if agent == "verifier":
            self.verify_runs += 1
            if self.raise_finding_once and self.verify_runs == 1:
                return ag.VerifyOut(
                    findings=[ag.FindingOut(severity="high", safety=False, text="Add startup fault-handling requirement.", related=["R1"])]
                )
            return ag.VerifyOut(findings=[])
        if agent == "test_planner":
            return traceability.TestPlan(
                tests=[
                    traceability.TestOut(
                        key="V1",
                        title="Angle accuracy",
                        owner="Software",
                        covers=["R1"],
                        procedure="Run unit test.",
                        pass_if="Error <= 2 deg",
                        metric="error_deg",
                        unit="deg",
                        min=0.0,
                        max=2.0,
                        stage="design",
                    )
                ],
                cannot_test=[],
            )
        if agent == "router":
            return changes.Route(action="forward", handler="None", reason="Routine.", earlier_id=None)
        return "done"


@pytest.mark.asyncio
async def test_autopilot_drives_project_from_idea_through_g2_with_finding_fix_cycle(tmp_path):
    gw = ScriptedGateway(raise_finding_once=True)
    eng = BuildAnythingEngine(root=tmp_path, papers=FakePapers())
    eng.gateway = lambda led: gw  # type: ignore[method-assign]

    created = eng.create_project(name="Auto Bot", aim="Hold a camera level.", scope="Desktop prototype")
    pid = created["id"]

    policy = autopilot.AutopilotPolicy(
        target_gate="G2",
        concept_answers="Keep parts under $100 USD.",
        team=["Software"],
        cost_budget_usd=100.0,
        max_rounds=10,
    )
    res = await autopilot.run_project(eng, pid, policy)

    assert res["status"] == "reached_target"
    assert set(["G0", "G1", "G2"]).issubset(set(res["gatesApproved"]))
    assert gw.verify_runs == 2  # revised plan after high finding, then re-verified clean
    assert any(a["action"] == "talk_concept" for a in res["actionsTaken"])
    assert any(a["action"] == "decide_findings" for a in res["actionsTaken"])
    assert any(a["action"] == "approve_gate" and a["gate"] == "G2" for a in res["actionsTaken"])
    assert "gateReport" in res and "R1" in res["gateReport"]


@pytest.mark.asyncio
async def test_autopilot_respects_spend_limit_cap(tmp_path):
    gw = ScriptedGateway(raise_finding_once=False)
    eng = BuildAnythingEngine(root=tmp_path, papers=FakePapers())
    eng.gateway = lambda led: gw  # type: ignore[method-assign]
    created = eng.create_project(name="Budget Bot", aim="Test spend cap.", limit_usd=5.0)
    pid = created["id"]
    led = eng.ledger(pid)
    led.append(Actor.system("gateway"), "spend.recorded", area="Headquarters", usd=3.0)

    res = await autopilot.run_project(eng, pid, autopilot.AutopilotPolicy(target_gate="G2", max_spend_usd=2.5))
    assert res["status"] == "spend_limit"
    assert res["spentUsd"] >= 2.5
    assert gw.calls == []


@pytest.mark.asyncio
async def test_autopilot_never_bypasses_failing_gate_blockers(tmp_path):
    gw = ScriptedGateway(raise_finding_once=False)
    eng = BuildAnythingEngine(root=tmp_path, papers=FakePapers())
    eng.gateway = lambda led: gw  # type: ignore[method-assign]

    created = eng.create_project(name="Blocked Bot", aim="Needs real answer.")
    pid = created["id"]
    # Disable concept auto-approval -> autopilot must stop cleanly with needs_input
    res = await autopilot.run_project(
        eng,
        pid,
        autopilot.AutopilotPolicy(target_gate="G1", auto_approve_concept=False, max_rounds=4),
    )
    assert res["status"] == "needs_input"
    assert res["gatesApproved"] == []
    assert any(n["kind"] == "concept" for n in res["remainingNeeds"])


def test_batch_confirm_records_and_net_upsert_merge(tmp_path):
    eng = BuildAnythingEngine(root=tmp_path, papers=FakePapers())
    pid = eng.create_project(name="Circuit Bot", aim="Drive two servos.")["id"]
    led = eng.ledger(pid)

    # Propose a safe component, a safety fuse component, and verified + unverified parameters
    c_mcu = led.propose(Actor.agent("electrical"), "component", part_number="Nano-Every", role="MCU")
    c_fuse = led.propose(Actor.agent("electrical"), "component", part_number="Fuse-2A", role="Mains fuse protection")
    p_ok = led.propose(Actor.agent("datasheet"), "parameter", component=c_mcu, kind="op_supply_v", label="VDD", min=4.5, typ=5.0, max=5.5, unit="V", value_on_page=True)
    p_bad = led.propose(Actor.agent("datasheet"), "parameter", component=c_mcu, kind="abs_max_supply_v", label="ABS", max=6.0, unit="V", value_on_page=False)

    # only_verified=True skips safety fuse and unverified parameter
    batch1 = eng.confirm_records(pid, record_types=["component", "parameter"], only_verified=True)
    confirmed_ids = {item["id"] for item in batch1["confirmed"]}
    assert c_mcu in confirmed_ids and p_ok in confirmed_ids
    assert c_fuse not in confirmed_ids and p_bad not in confirmed_ids
    assert len(batch1["skipped"]) == 2

    # only_verified=False confirms the remaining items
    batch2 = eng.confirm_records(pid, record_types=["component", "parameter"], only_verified=False)
    confirmed_ids2 = {item["id"] for item in batch2["confirmed"]}
    assert c_fuse in confirmed_ids2 and p_bad in confirmed_ids2

    # Upsert two separate ground nets (referencing components by part_number!) then merge them
    n1 = eng.upsert_net(pid, name="USB_GND", kind="ground", nominal_v=0.0, members=[{"component": "Nano-Every", "pin": "GND1", "role": "gnd"}])
    n2 = eng.upsert_net(pid, name="SERVO_GND", kind="ground", nominal_v=0.0, members=[{"component": "Fuse-2A", "pin": "RTN", "role": "gnd"}])
    assert n1["confirmed"] and n2["confirmed"]

    merged = eng.merge_nets(pid, source_names=["USB_GND", "SERVO_GND"], target_name="GND")
    assert merged["name"] == "GND" and merged["memberCount"] == 2
    active_nets = [n for n in led.state().of_type("net") if n["status"] in ("proposed", "confirmed")]
    assert len(active_nets) == 1 and active_nets[0]["fields"]["name"] == "GND"
