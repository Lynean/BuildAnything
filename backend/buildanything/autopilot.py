"""Policy-driven full automation runner (Autopilot) for headless BuildAnything.

Drives a project synchronously through Headquarters and department agents up to a
target gate (default G4 / Check), applying explicit approval policies while preserving
all automatic engineering checks, Ledger provenance, and spend/safety guardrails.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from . import (
    changes,
    designneeds,
    firmware,
    gatereport,
    gates,
    headquarters as hq,
    interfaces as itf,
    mechanical,
    shape,
    software,
    traceability,
)
from .engine import BuildAnythingEngine, EngineError
from .ledger import Actor


class AutopilotPolicy(BaseModel):
    """Explicit automation rules and safety guardrails for an autopilot run."""

    target_gate: str = Field(default="G4", description="Gate to reach and approve (e.g. G0, G1, G2, G4). Defaults to G4 (Check).")
    max_spend_usd: float | None = Field(default=None, description="Optional hard spend cap in USD for this run (defaults to project limit).")
    max_rounds: int = Field(default=12, ge=1, le=50, description="Maximum advance + decision rounds before stopping.")
    max_steps_per_round: int = Field(default=24, ge=1, le=64, description="Maximum HQ steps per round.")
    actor: str = Field(default="autopilot", description="Actor name written to Ledger events.")

    auto_approve_concept: bool = Field(default=True, description="Automatically approve the drafted concept once prepared.")
    concept_answers: str | None = Field(default=None, description="Optional upfront answers/constraints sent to Concept Partner if it asks open questions.")
    team: list[str] | None = Field(default=None, description="Optional explicit team departments when approving the concept.")

    auto_confirm_verified: bool = Field(default=True, description="Auto-confirm verified claims, requirements, tasks, parts, components, value_on_page limits, nets, tests, and verified device facts.")
    auto_confirm_unverified: bool = Field(default=False, description="Also confirm unverified parameters/facts and safety components without pausing.")
    auto_autotest: bool = Field(default=True, description="Auto-enable Run code and tests for desktop and simulation programs.")
    auto_decide_findings: Literal["fix_high_med", "fix_all", "accept_all", "stop"] = Field(
        default="fix_high_med",
        description="How to decide Verifier findings: fix_high_med (default), fix_all, accept_all, or stop.",
    )
    auto_accept_disputed_warnings: bool = Field(default=True, description="Auto-accept compatibility warnings where Electrical recorded a documented dispute.")
    auto_approve_changes: Literal["recommended", "all", "stop"] = Field(
        default="recommended",
        description="Auto-approve open reviewed Change Requests: recommended (review verdict == approve), all, or stop.",
    )
    auto_accept_criteria_proposals: bool = Field(default=True, description="Auto-tick stage criteria when Headquarters' check marks them met.")
    auto_accept_test_proposals: bool = Field(default=True, description="Auto-accept simulation/software proposed test results so the app judges them against limits.")
    auto_ack_packets: bool = Field(default=True, description="Auto-acknowledge interface packet versions for consumers.")
    auto_approve_gates: bool = Field(default=True, description="Automatically approve each gate up to target_gate once blockers == 0.")

    cost_budget_usd: float | None = Field(default=None, description="Optional parts cost budget to set upfront if none exists.")
    cost_currency: str = Field(default="USD", description="Currency for cost_budget_usd.")
    mass_budget_g: float | None = Field(default=None, description="Optional mass budget in grams to set upfront if none exists.")
    auto_close_asks: bool = Field(default=False, description="Close open department tool asks automatically (off by default).")


def _within_target(order: list[str], current: str, target: str) -> bool:
    if target not in order or current not in order:
        return current == target
    return order.index(current) <= order.index(target)


async def run_project(
    engine: BuildAnythingEngine,
    project_id: str,
    policy: AutopilotPolicy | None = None,
) -> dict[str, Any]:
    """Drive a project automatically under the given policy until target_gate, blocker, or cap."""
    pol = policy or AutopilotPolicy()
    led = engine.ledger(project_id)
    who = Actor.human(pol.actor)
    actions_taken: list[dict[str, Any]] = []
    concept_answered = False

    def record(action: str, **detail: Any) -> None:
        actions_taken.append({"action": action, **detail})

    def finish(status: str, reason: str = "") -> dict[str, Any]:
        snap = engine.status_snapshot(project_id)
        report_gate = pol.target_gate if pol.target_gate in [g["id"] for g in snap["gates"]] else snap["currentGate"]
        report = None
        if status == "reached_target" and report_gate:
            try:
                report = engine.get_gate_report(project_id, report_gate)
            except EngineError:
                report = None
        return {
            "status": status,
            "reason": reason,
            "projectId": project_id,
            "targetGate": pol.target_gate,
            "currentGate": snap["currentGate"],
            "gatesApproved": [g["id"] for g in snap["gates"] if g["approved"]],
            "spentUsd": snap["spentUsd"],
            "limitUsd": snap["limitUsd"],
            "actionsTaken": actions_taken,
            "remainingNeeds": snap["needs"],
            "blockers": snap["blockers"],
            "pendingCounts": snap["pendingCounts"],
            "deliverables": snap["deliverables"],
            **({"gateReport": report["report"]} if report else {}),
        }

    # Check if already at target
    initial_state = led.state()
    if pol.target_gate in initial_state.gates_approved:
        return finish("reached_target", f"{pol.target_gate} was already approved.")

    # Optional upfront budgets
    roll = mechanical.rollup(led, initial_state)
    if pol.cost_budget_usd is not None and "cost" not in roll["budget"]:
        engine.procurement_action(
            project_id,
            "set_budget",
            {"kind": "cost", "limit": pol.cost_budget_usd, "currency": pol.cost_currency},
            actor=pol.actor,
        )
        record("set_budget", kind="cost", limit=pol.cost_budget_usd, currency=pol.cost_currency)
    if pol.mass_budget_g is not None and "mass_g" not in roll["budget"]:
        engine.procurement_action(
            project_id,
            "set_budget",
            {"kind": "mass_g", "limit": pol.mass_budget_g},
            actor=pol.actor,
        )
        record("set_budget", kind="mass_g", limit=pol.mass_budget_g)

    for round_idx in range(1, pol.max_rounds + 1):
        state = led.state()
        events = led.events()

        if pol.target_gate in state.gates_approved:
            return finish("reached_target", f"Approved {pol.target_gate}.")
        if hq.paused(events):
            return finish("paused", "Project is paused; resume before running autopilot.")
        if pol.max_spend_usd is not None and state.spent_usd >= pol.max_spend_usd:
            return finish("spend_limit", f"Reached autopilot spend cap (${state.spent_usd:.2f} >= ${pol.max_spend_usd:.2f}).")
        if state.spent_usd >= state.limit_usd:
            return finish("spend_limit", f"Reached project spend limit (${state.spent_usd:.2f} >= ${state.limit_usd:.2f}).")

        # 1. Advance Headquarters & parallel department jobs synchronously (zero debounce)
        adv = await engine.advance_project(project_id, max_steps=pol.max_steps_per_round, immediate=True)
        if adv["finishedSteps"]:
            record("advance", round=round_idx, steps=adv["finishedSteps"])
        if adv["failedSteps"]:
            record("advance_failed", round=round_idx, failures=adv["failedSteps"])

        state = led.state()
        events = led.events()
        broken = hq.failure(events)
        if broken:
            return finish("failed", f"{broken.get('label', broken.get('step'))}: {broken.get('message', '')}")
        if pol.target_gate in state.gates_approved:
            return finish("reached_target", f"Approved {pol.target_gate}.")

        acted = False

        # 2. Concept stage
        if not hq.concept_approved(led):
            drafts = [d for d in state.of_type("concept_draft") if "summary" in d["fields"]]
            if drafts:
                open_q = drafts[-1]["fields"].get("open_questions", [])
                if open_q and pol.concept_answers and not concept_answered:
                    await engine.talk_concept(project_id, pol.concept_answers)
                    concept_answered = True
                    record("talk_concept", answered_questions=len(open_q))
                    acted = True
                    continue
                if pol.auto_approve_concept:
                    engine.approve_concept(project_id, team=pol.team, actor=pol.actor)
                    record("approve_concept", team=pol.team or shape.team(led.state()))
                    acted = True

        # 3. Verifier findings
        state = led.state()
        if pol.auto_decide_findings != "stop":
            all_findings = state.of_type("finding")
            latest_run = max((f["fields"].get("run", 0) for f in all_findings), default=0)
            decisions: list[dict[str, Any]] = []
            # Close findings previously marked 'fix' once Verifier has re-run on a newer plan
            for f in gates.open_high_findings(state):
                earlier = f.get("decision")
                if earlier and earlier.get("decision") == "fix" and latest_run > earlier.get("run", 0):
                    decisions.append({"id": f["id"], "decision": "fixed", "reason": "Verified on revised plan."})
            # Decide undecided findings
            candidates = (
                [f for f in all_findings if f["status"] == "proposed" and not f.get("decision")]
                if pol.auto_decide_findings in ("fix_all", "accept_all")
                else [f for f in gates.open_findings_to_decide(state) if not f.get("decision")]
            )
            for f in candidates:
                if pol.auto_decide_findings == "accept_all":
                    decisions.append({"id": f["id"], "decision": "accept", "reason": "Accepted under autopilot policy."})
                else:
                    decisions.append({"id": f["id"], "decision": "fix", "reason": "Fix in plan revision."})
            if decisions:
                res = engine.decide_findings(project_id, decisions, actor=pol.actor)
                ok_ids = [r["id"] for r in res["results"] if r["ok"]]
                if ok_ids:
                    record("decide_findings", count=len(ok_ids), mode=pol.auto_decide_findings)
                    acted = True

        # 4. Batch confirm proposed records
        if pol.auto_confirm_verified or pol.auto_confirm_unverified:
            res = engine.confirm_records(
                project_id,
                only_verified=not pol.auto_confirm_unverified,
                actor=pol.actor,
            )
            if res["confirmedCount"] > 0:
                by_type: dict[str, int] = {}
                for item in res["confirmed"]:
                    by_type[item["type"]] = by_type.get(item["type"], 0) + 1
                record("confirm_records", count=res["confirmedCount"], by_type=by_type)
                acted = True

        # 5. Acknowledge interface packet versions
        if pol.auto_ack_packets:
            acked = []
            for name, entry in led.state().packets.items():
                for consumer in entry["packet"]["consumers"]:
                    if consumer not in entry["acks"]:
                        itf.acknowledge(led, name, consumer, who)
                        acked.append(f"{name}:{consumer}")
            if acked:
                record("ack_packets", packets=acked)
                acted = True

        # 6. Enable software/simulation autotest
        if pol.auto_autotest:
            events = led.events()
            decided = {e["data"].get("device") for e in events if e["kind"] == "software.autotest"}
            enabled = []
            for device in firmware.devices(led.root):
                if device not in decided and firmware.is_computer(led.root, device) and any(not f.get("generated") for f in firmware.scan_workspace(led.root, device)):
                    software.allow_autotest(led, device, True, who)
                    enabled.append(device)
            if enabled:
                record("enable_autotest", devices=enabled)
                acted = True

        # 7. Accept documented Electrical compatibility disputes
        if pol.auto_accept_disputed_warnings:
            accepted_warns = []
            for dispute in designneeds.disputes(led):
                why = dispute["why"].strip()
                reason = why if len(why) >= 8 else "Accepted documented Electrical dispute under autopilot policy."
                designneeds.accept_warning(led, dispute["message"], reason, who)
                accepted_warns.append(dispute["message"][:120])
            if accepted_warns:
                record("accept_disputed_warnings", count=len(accepted_warns))
                acted = True

        # 8. Open reviewed Change Requests
        if pol.auto_approve_changes != "stop":
            approved_changes = []
            for ch in changes.view(led):
                if ch["status"] != "open" or not ch.get("review"):
                    continue
                if ch["byKind"] == "agent" and not ch.get("triaged"):
                    continue
                if pol.auto_approve_changes == "all" or ch["review"].get("recommendation") == "approve":
                    try:
                        changes.approve(led, ch["id"], "Approved under autopilot policy.", who)
                        approved_changes.append(ch["id"])
                    except changes.ChangeError:
                        pass
            if approved_changes:
                record("approve_changes", ids=approved_changes)
                acted = True

        # 9. Accept test proposals
        if pol.auto_accept_test_proposals:
            tview = traceability.view(led)
            accepted_props = []
            for t in tview.get("tests", []):
                if t.get("status") != "confirmed":
                    continue
                for prop in t.get("proposals") or []:
                    try:
                        traceability.accept_proposal(led, prop["id"], who)
                        accepted_props.append(prop["id"])
                    except traceability.TraceError:
                        pass
            if accepted_props:
                record("accept_test_proposals", ids=accepted_props)
                acted = True

        # 10. Accept Headquarters-verified gate criterion proposals
        state = led.state()
        current_gate = gates.current_gate(state)
        if pol.auto_accept_criteria_proposals and current_gate:
            accepted_criteria = []
            for crit in gates.criteria_view(state, current_gate, led.events()):
                prop = crit.get("proposal")
                if not crit["met"] and prop and prop.get("met") and not prop.get("rejected"):
                    engine.set_gate_criterion(project_id, current_gate, crit["index"], accept_proposal=True, actor=pol.actor)
                    accepted_criteria.append(crit["index"])
            if accepted_criteria:
                record("accept_criteria", gate=current_gate, indices=accepted_criteria)
                acted = True

        # 11. Optionally close asks
        if pol.auto_close_asks:
            closed = engine.close_asks(project_id, reason="Closed under autopilot policy.", actor=pol.actor)
            if closed["closedCount"] > 0:
                record("close_asks", count=closed["closedCount"])
                acted = True

        # 12. Approve current gate if all automatic checks & blockers pass and within target_gate
        state = led.state()
        current_gate = gates.current_gate(state)
        order = gates.order(state)
        if pol.auto_approve_gates and current_gate and _within_target(order, current_gate, pol.target_gate):
            blockers = gatereport.blockers(current_gate, state, led)
            if not blockers and hq.next_action(led) is None:
                engine.approve_gate(project_id, current_gate, actor=pol.actor)
                record("approve_gate", gate=current_gate)
                acted = True
                if current_gate == pol.target_gate:
                    return finish("reached_target", f"Approved {pol.target_gate}.")

        if not acted and hq.next_action(led) is None:
            return finish("needs_input", "Autopilot paused because remaining items require caller input or manual engineering resolution.")

    return finish("max_rounds", f"Stopped after {pol.max_rounds} autopilot rounds.")
