"""Unified headless engine for BuildAnything.

All AI-callable interfaces (MCP server, JSON CLI, and FastAPI HTTP API) delegate to
BuildAnythingEngine so there is a single source of truth for project lifecycle,
batch operations, synchronous Headquarters execution, and department actions.
"""
from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Any

from . import (
    bench,
    changes,
    ci,
    cloud,
    compat,
    connectors as conn,
    datasheets,
    designneeds,
    devicefacts,
    documents,
    electrical_api,
    files,
    firmware,
    gatereport,
    gates,
    geometry,
    headquarters as hq,
    interfaces as itf,
    mechanical,
    overview,
    procurement,
    protocol,
    providers as prov,
    services as reception,
    shape,
    simruns,
    skills as skillbook,
    software,
    traceability,
    workspace,
)
from .citations import ArxivIndex, PaperIndex
from .gateway import (
    Gateway,
    MissingProviderKey,
    ModelProvider,
    OpenAIProviderAdapter,
    PRICES,
    Price,
    SpendLimitReached,
)
from .ledger import Actor, Ledger, LedgerError, PermissionDenied, ProjectState

DATA_ROOT = Path(os.environ.get("BUILDANYTHING_DATA", Path(__file__).resolve().parents[2] / "projects"))

CONFIRMABLE_TYPES = (
    "claim",
    "requirement",
    "task",
    "interface",
    "part_proposal",
    "component",
    "parameter",
    "net",
    "test",
    "device_fact",
)


class EngineError(ValueError):
    """Domain or input error surfaced cleanly to MCP, CLI, and HTTP callers."""


def _actor(name: str | None) -> Actor:
    return Actor.human(name.strip() if isinstance(name, str) and name.strip() else None)


class BuildAnythingEngine:
    """Headless programmatic controller over a BuildAnything projects root."""

    def __init__(
        self,
        root: Path | str = DATA_ROOT,
        provider: ModelProvider | None = None,
        papers: PaperIndex | None = None,
        prices: dict[str, Price] | None = None,
        secrets: prov.SecretStore | None = None,
    ) -> None:
        self.root = Path(root)
        self.secret_store = secrets or prov.KeyringStore()
        self.model_provider = provider or OpenAIProviderAdapter(self.secret_store)
        self.paper_index = papers or ArxivIndex()
        self.price_table = prices or PRICES
        self.app_ledger = Ledger(self.root / "_app")
        self.registry = conn.Registry(self.app_ledger)
        self.services = hq.Services(self.paper_index, self.registry)
        self.cloud_store = cloud.Store(self.app_ledger, self.secret_store)
        self._locks: dict[str, asyncio.Lock] = {}

    def gateway(self, led: Ledger) -> Gateway:
        return Gateway(led, self.model_provider, self.price_table)

    def _lock(self, project_id: str) -> asyncio.Lock:
        return self._locks.setdefault(project_id, asyncio.Lock())

    async def _guarded(self, project_id: str, coro: Any) -> Any:
        try:
            async with self._lock(project_id):
                return await coro
        except (SpendLimitReached, MissingProviderKey, LedgerError, hq.HeadquartersError) as exc:
            raise EngineError(str(exc)) from exc

    def ledger(self, project_id: str) -> Ledger:
        if not re.fullmatch(r"[a-z0-9-]{1,80}", project_id):
            raise EngineError(f"Invalid project id: {project_id!r}")
        path = self.root / project_id
        if not (path / "ledger" / "events.jsonl").exists() and not path.exists():
            raise EngineError(f"Project not found: {project_id}")
        if not path.exists():
            raise EngineError(f"Project not found: {project_id}")
        return Ledger(path)

    def _disconnected(self) -> set[str]:
        state: dict[str, bool] = {}
        for event in self.app_ledger.events():
            if event["kind"] == "project.disconnected":
                state[event["data"]["id"]] = bool(event["data"].get("off", True))
        return {k for k, off in state.items() if off}

    # ---- Projects & Status ----

    def list_projects(self, include_disconnected: bool = False) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        found: list[dict[str, Any]] = []
        off = self._disconnected()
        for path in sorted(self.root.iterdir()):
            if not path.name.startswith("_") and (path / "ledger" / "events.jsonl").exists():
                if not include_disconnected and path.name in off:
                    continue
                state = Ledger(path).state()
                found.append(
                    {
                        "id": path.name,
                        "name": state.meta.get("name"),
                        "aim": state.meta.get("aim", ""),
                        "currentGate": gates.current_gate(state),
                        "gatesApproved": list(state.gates_approved),
                        "spentUsd": round(state.spent_usd, 4),
                        "limitUsd": state.limit_usd,
                        **({"disconnected": path.name in off} if include_disconnected else {}),
                    }
                )
        return found

    def create_project(
        self,
        name: str,
        aim: str = "",
        scope: str = "",
        limit_usd: float | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        if not name.strip():
            raise EngineError("A project needs a name.")
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "project"
        project_id = f"{slug}-{uuid.uuid4().hex[:6]}"
        path = self.root / project_id
        path.mkdir(parents=True)
        workspace.write_git_files(path)
        led = Ledger(path)
        who = _actor(actor)
        led.append(who, "project.created", name=name.strip(), aim=aim.strip(), scope=scope.strip())
        if limit_usd is not None:
            if limit_usd <= 0:
                raise EngineError("limit_usd must be positive.")
            led.append(who, "limit.changed", usd=float(limit_usd))
        workspace.init(path)
        workspace.commit(path, "Create project")
        return self.status_snapshot(project_id)

    def _pending_counts(self, led: Ledger, state: ProjectState, events: list[dict[str, Any]]) -> dict[str, int]:
        gate = gates.current_gate(state)
        counts: dict[str, int] = {}
        for rtype in ("claim", "requirement", "task", "interface", "part_proposal", "component", "net", "test", "device_fact"):
            n = len(state.of_type(rtype, "proposed"))
            if n:
                counts[rtype] = n
        params = state.of_type("parameter", "proposed")
        if params:
            counts["parameter"] = len(params)
            counts["parameter_verified"] = sum(1 for p in params if p["fields"].get("value_on_page"))
        open_findings = [f for f in gates.open_findings_to_decide(state) if not f.get("decision")]
        if open_findings:
            counts["finding_undecided"] = len(open_findings)
        fixing = [f for f in gates.open_high_findings(state) if f.get("decision", {}).get("decision") == "fix"]
        if fixing:
            counts["finding_fixing"] = len(fixing)
        questions = [r for r in hq.requests_view(events) if r["status"] == "waiting_for_you"]
        if questions:
            counts["question"] = len(questions)
        open_changes = [c for c in changes.view(led) if c["status"] == "open"]
        if open_changes:
            counts["change"] = len(open_changes)
        disputes = designneeds.disputes(led)
        if disputes:
            counts["dispute"] = len(disputes)
        asks = [a for a in reception.asks(self.app_ledger) if a["project"] == led.root.name]
        if asks:
            counts["ask"] = len(asks)
        if gate:
            cprops = [c for c in gates.criteria_view(state, gate, events) if not c["met"] and c.get("proposal") and c["proposal"].get("met") and not c["proposal"].get("rejected")]
            if cprops:
                counts["criterion_proposal"] = len(cprops)
        packet_acks = sum(1 for entry in state.packets.values() for c in entry["packet"]["consumers"] if c not in entry["acks"])
        if packet_acks:
            counts["packet_ack"] = packet_acks
        conn_reqs = [r for r in self.cloud_store.requests() if r.get("status") == "waiting" and r.get("project") == led.root.name]
        if conn_reqs:
            counts["connection_write"] = len(conn_reqs)
        return counts

    def status_snapshot(self, project_id: str) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        events = led.events()
        gate = gates.current_gate(state)
        blockers = [{"owner": owner, "text": text} for owner, text in (gatereport.blockers(gate, state, led) if gate else [])]
        drafts = [d for d in state.of_type("concept_draft") if "summary" in d["fields"]]
        latest_concept = drafts[-1]["fields"] if drafts else None
        reports_dir = led.root / "reports"
        reports = sorted(p.name for p in reports_dir.glob("*.md")) if reports_dir.is_dir() else []
        parts = mechanical.current_parts(state)
        components = [c for c in state.of_type("component") if c["status"] != "rejected"]
        nets = [n for n in state.of_type("net") if n["status"] in ("proposed", "confirmed")]
        devices = firmware.devices(led.root)
        return {
            "id": project_id,
            "name": state.meta.get("name"),
            "aim": state.meta.get("aim", ""),
            "scope": state.meta.get("scope", ""),
            "team": shape.team(state),
            "conceptApproved": hq.concept_approved(led),
            "conceptSummary": (latest_concept.get("summary", "")[:600] if latest_concept else ""),
            "conceptOpenQuestions": latest_concept.get("open_questions", []) if latest_concept and not hq.concept_approved(led) else [],
            "currentGate": gate,
            "currentStage": gates.stage(gate, state) if gate else "Complete",
            "gates": [
                {
                    "id": g["id"],
                    "name": g.get("title") or g["name"],
                    "approved": g["id"] in state.gates_approved,
                    "imported": g["id"] in state.gates_imported,
                }
                for g in gates.plan(state)
            ],
            "paused": hq.paused(events),
            "nextAction": hq.next_action(led),
            "running": hq.work_view(led).get("running", []),
            "needs": hq.needs(led),
            "openQuestions": [
                {"id": r["id"], "from": r["from"], "question": r["question"]}
                for r in hq.requests_view(events)
                if r["status"] == "waiting_for_you"
            ],
            "blockers": blockers,
            "pendingCounts": self._pending_counts(led, state, events),
            "spentUsd": round(state.spent_usd, 4),
            "limitUsd": state.limit_usd,
            "deliverables": {
                "parts": len(parts),
                "components": len(components),
                "nets": len(nets),
                "devices": devices,
                "simulationRuns": len(simruns.runs(led.root)),
                "reports": reports,
            },
            "eventCount": len(events),
        }

    def get_gate_report(self, project_id: str, gate: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        target = gate or gates.current_gate(state) or (gates.order(state)[-1] if gates.order(state) else "G0")
        if target not in gates.order(state):
            raise EngineError(f"Unknown gate {target!r}. Available: {', '.join(gates.order(state))}")
        saved = next((e["data"].get("report") for e in reversed(led.events()) if e["kind"] == "gate.approved" and e["data"].get("gate") == target), None)
        text = saved or gatereport.report(led, target)
        blockers = [{"owner": o, "text": t} for o, t in gatereport.blockers(target, state, led)] if target not in state.gates_approved else []
        return {
            "projectId": project_id,
            "gate": target,
            "stage": gates.stage(target, state),
            "approved": target in state.gates_approved,
            "blockers": blockers,
            "report": text,
        }

    # ---- Orchestration ----

    async def advance_project(
        self,
        project_id: str,
        max_steps: int = hq.MAX_STEPS,
        immediate: bool = True,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        before_count = len(led.events())
        await hq.advance(
            led,
            self.gateway(led),
            self.services,
            guard=lambda work: self._guarded(project_id, work),
            immediate=immediate,
            max_steps=max_steps,
        )
        new_events = led.events()[before_count:]
        finished = [e["data"]["step"] for e in new_events if e["kind"] == "hq.finished"]
        failed = [{"step": e["data"]["step"], "message": e["data"].get("message", ""), "department": e["data"].get("department")} for e in new_events if e["kind"] == "hq.failed"]
        return {
            "stepsExecuted": len(finished),
            "finishedSteps": finished,
            "failedSteps": failed,
            "status": self.status_snapshot(project_id),
        }

    # ---- Concept, Findings, Questions, Batch Confirm/Reject, Gates ----

    async def talk_concept(self, project_id: str, message: str) -> dict[str, Any]:
        if not message.strip():
            raise EngineError("message is required.")
        led = self.ledger(project_id)
        await self._guarded(project_id, hq.talk_to_concept(led, self.gateway(led), message.strip(), self.services))
        state = led.state()
        drafts = state.of_type("concept_draft")
        latest = drafts[-1]["fields"] if drafts else {}
        return {
            "reply": latest.get("reply", ""),
            "summary": latest.get("summary", ""),
            "decisions": latest.get("decisions", []),
            "openQuestions": latest.get("open_questions", []),
            "questions": latest.get("questions", []),
            "shape": shape.view(led),
            "status": self.status_snapshot(project_id),
        }

    def approve_concept(
        self,
        project_id: str,
        team: list[str] | None = None,
        gate_plan: list[dict[str, Any]] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        try:
            hq.approve_concept(led, _actor(actor), team, gate_plan)
        except (hq.HeadquartersError, shape.ShapeError, gates.GateError) as exc:
            raise EngineError(str(exc)) from exc
        workspace.commit(led.root, "Approve concept")
        return self.status_snapshot(project_id)

    def confirm_records(
        self,
        project_id: str,
        ids: list[str] | None = None,
        record_types: list[str] | None = None,
        only_verified: bool = True,
        actor: str | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        who = _actor(actor)
        confirmed: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []

        if ids:
            for rid in ids:
                rec = state.records.get(rid)
                if rec is None:
                    skipped.append({"id": rid, "reason": "not found"})
                    continue
                if rec["type"] == "finding":
                    skipped.append({"id": rid, "reason": "use decide_findings for findings"})
                    continue
                if rec["status"] != "proposed":
                    skipped.append({"id": rid, "reason": f"status is {rec['status']}"})
                    continue
                if rec["type"] == "part_proposal":
                    hq.mark_part_proposal(led, rid, True, who)
                else:
                    led.append(who, "record.confirmed", id=rid)
                confirmed.append({"id": rid, "type": rec["type"]})
            return {"confirmed": confirmed, "skipped": skipped, "confirmedCount": len(confirmed)}

        wanted = set(record_types) if record_types else set(CONFIRMABLE_TYPES)
        unknown = wanted - set(CONFIRMABLE_TYPES)
        if unknown:
            raise EngineError(f"Unknown record_types: {', '.join(sorted(unknown))}. Allowed: {', '.join(CONFIRMABLE_TYPES)}")

        for rtype in ("claim", "requirement", "task", "interface", "net"):
            if rtype not in wanted:
                continue
            for rec in state.of_type(rtype, "proposed"):
                led.append(who, "record.confirmed", id=rec["id"])
                confirmed.append({"id": rec["id"], "type": rtype})

        if "part_proposal" in wanted:
            for rec in state.of_type("part_proposal", "proposed"):
                hq.mark_part_proposal(led, rec["id"], True, who)
                confirmed.append({"id": rec["id"], "type": "part_proposal"})

        if "component" in wanted:
            if only_verified:
                allowed_ids = {c["id"] for c in designneeds.bulk_confirmable(led.state())}
                for rec in led.state().of_type("component", "proposed"):
                    if rec["id"] in allowed_ids:
                        led.append(who, "record.confirmed", id=rec["id"])
                        confirmed.append({"id": rec["id"], "type": "component"})
                    else:
                        skipped.append({"id": rec["id"], "reason": "safety or vague component requires explicit confirmation (only_verified=False or explicit id)"})
            else:
                for rec in led.state().of_type("component", "proposed"):
                    led.append(who, "record.confirmed", id=rec["id"])
                    confirmed.append({"id": rec["id"], "type": "component"})

        if "parameter" in wanted:
            for rec in led.state().of_type("parameter", "proposed"):
                if only_verified and not rec["fields"].get("value_on_page"):
                    skipped.append({"id": rec["id"], "reason": "value not matched on datasheet page"})
                    continue
                led.append(who, "record.confirmed", id=rec["id"])
                confirmed.append({"id": rec["id"], "type": "parameter"})

        if "test" in wanted:
            proposed_tests = led.state().of_type("test", "proposed")
            if proposed_tests:
                traceability.approve_all(led, who)
                for rec in proposed_tests:
                    confirmed.append({"id": rec["id"], "type": "test"})

        if "device_fact" in wanted:
            verdicts = devicefacts.review(led, led.state())
            for rec in led.state().of_type("device_fact", "proposed"):
                verdict = (verdicts.get(rec["id"]) or {}).get("verdict", "")
                if only_verified and verdict == "needs_you":
                    skipped.append({"id": rec["id"], "reason": "device fact failed automatic verification"})
                    continue
                led.append(who, "record.confirmed", id=rec["id"])
                confirmed.append({"id": rec["id"], "type": "device_fact"})

        return {"confirmed": confirmed, "skipped": skipped, "confirmedCount": len(confirmed)}

    def reject_records(self, project_id: str, ids: list[str], actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        who = _actor(actor)
        rejected: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []
        for rid in ids:
            rec = state.records.get(rid)
            if rec is None:
                skipped.append({"id": rid, "reason": "not found"})
                continue
            if rec["type"] == "finding":
                skipped.append({"id": rid, "reason": "use decide_findings for findings"})
                continue
            if rec["status"] != "proposed":
                skipped.append({"id": rid, "reason": f"status is {rec['status']}"})
                continue
            if rec["type"] == "part_proposal":
                hq.mark_part_proposal(led, rid, False, who)
            else:
                led.append(who, "record.rejected", id=rid)
            rejected.append({"id": rid, "type": rec["type"]})
        return {"rejected": rejected, "skipped": skipped, "rejectedCount": len(rejected)}

    def decide_findings(self, project_id: str, decisions: list[dict[str, Any]], actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        results = []
        for item in decisions:
            fid = str(item.get("id", "")).strip()
            decision = str(item.get("decision", "")).strip()
            reason = str(item.get("reason", "")).strip()
            try:
                gates.decide_finding(led, fid, decision, reason, who)
                results.append({"id": fid, "decision": decision, "ok": True})
            except gates.GateError as exc:
                results.append({"id": fid, "decision": decision, "ok": False, "error": str(exc)})
        return {"results": results, "status": self.status_snapshot(project_id)}

    def answer_questions(self, project_id: str, answers: list[dict[str, Any]], actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        results = []
        for item in answers:
            text = str(item.get("answer") or item.get("text") or "").strip()
            if item.get("request_id"):
                rid = str(item["request_id"]).strip()
                try:
                    hq.answer_request(led, rid, text, who)
                    results.append({"request_id": rid, "ok": True})
                except hq.HeadquartersError as exc:
                    results.append({"request_id": rid, "ok": False, "error": str(exc)})
            elif item.get("requirement_key"):
                key = str(item["requirement_key"]).strip()
                try:
                    traceability.clarify(led, key, text, who)
                    results.append({"requirement_key": key, "ok": True})
                except traceability.TraceError as exc:
                    results.append({"requirement_key": key, "ok": False, "error": str(exc)})
            else:
                results.append({"ok": False, "error": "Provide request_id or requirement_key with answer."})
        return {"results": results, "status": self.status_snapshot(project_id)}

    def approve_gate(self, project_id: str, gate: str | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        target = gate or gates.current_gate(state)
        if not target:
            raise EngineError("All gates are already approved.")
        try:
            gates.approve(led, target, _actor(actor))
        except gates.GateError as exc:
            raise EngineError(str(exc)) from exc
        workspace.commit(led.root, f"Approve gate {target}")
        return {"approvedGate": target, "report": self.get_gate_report(project_id, target), "status": self.status_snapshot(project_id)}

    def set_gate_criterion(
        self,
        project_id: str,
        gate: str,
        index: int,
        met: bool = True,
        note: str = "",
        accept_proposal: bool = False,
        reject_reason: str = "",
        actor: str | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        state = led.state()
        events = led.events()
        if accept_proposal or reject_reason:
            props = gates.criterion_proposals(events, gate)
            proposal = props.get(index)
            if not proposal:
                raise EngineError(f"No Headquarters proposal found for {gate} criterion {index}.")
            if accept_proposal:
                if not proposal.get("met"):
                    raise EngineError("Headquarters judged that criterion as not met yet.")
                gates.mark_criterion(led, gate, index, True, proposal.get("reason", "Accepted Headquarters check."), who)
            else:
                led.append(who, "criterion.proposal_rejected", gate=gate, index=index, reason=reject_reason.strip()[:300])
        else:
            try:
                gates.mark_criterion(led, gate, index, met, note, who)
            except gates.GateError as exc:
                raise EngineError(str(exc)) from exc
        return {"gate": gate, "criteria": gates.criteria_view(led.state(), gate, led.events())}

    # ---- Departments ----

    async def talk_department(
        self,
        project_id: str,
        department: str,
        message: str,
        command_type: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        if department not in hq.DEPARTMENTS:
            raise EngineError(f"Unknown department {department!r}. Choose from: {', '.join(hq.DEPARTMENTS)}")
        if not message.strip():
            raise EngineError("message is required.")
        led = self.ledger(project_id)
        if command_type:
            ctype = command_type.strip().upper()
            if ctype not in ("RECHECK", "TASK"):
                raise EngineError("command_type must be RECHECK or TASK.")
            led.append(_actor(actor), "command.person", department=department, type=ctype, reason=message.strip()[:2000])
            return {"queued": True, "department": department, "type": ctype, "status": self.status_snapshot(project_id)}
        await self._guarded(project_id, hq.talk_to_department(led, self.gateway(led), department, message.strip(), self.services))
        thread = hq.thread(led.events(), department)
        latest_reply = next((m for m in reversed(thread) if m.get("role") == "agent"), None)
        return {
            "department": department,
            "reply": latest_reply,
            "latestReport": protocol.latest(led.events(), department),
            "status": self.status_snapshot(project_id),
        }

    # ---- Mechanical ----

    def mechanical_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "summary":
            state = led.state()
            parts = mechanical.current_parts(state)
            return {
                "parts": [part["fields"] | {"id": part["id"]} for part in parts],
                "proposedParts": [r["fields"] | {"id": r["id"]} for r in state.of_type("part_proposal", "proposed")],
                "openChecks": mechanical.open_checks(led),
                "rollup": mechanical.rollup(led, state),
                "releases": mechanical.releases(led),
                "modelWaivers": designneeds.model_waivers(led),
            }
        if action == "add_part":
            rid = mechanical.add_part(
                led,
                {
                    "number": str(p.get("number", "")).strip(),
                    "name": str(p.get("name", "")).strip(),
                    "material": str(p.get("material", "")).strip(),
                    "process": str(p.get("process", "")).strip(),
                    "qty": int(p.get("qty", 1)),
                    "mass_g": p.get("mass_g"),
                    "unit_cost": p.get("unit_cost"),
                },
                who,
            )
            return {"id": rid, "parts": len(mechanical.current_parts(led.state()))}
        if action == "revise_part":
            number = str(p.get("number", "")).strip()
            reason = str(p.get("reason", "")).strip()
            updates = {k: v for k, v in p.items() if k in mechanical.FIELD_CHECKS and v is not None}
            return mechanical.revise(led, number, updates, reason, who)
        if action == "waive_cad":
            designneeds.waive_model(led, str(p.get("number", "")), str(p.get("reason", "")), who)
            return {"ok": True, "waived": str(p.get("number", ""))}
        if action == "close_check":
            mechanical.close_check(led, str(p.get("part", "")), str(p.get("check", "")), str(p.get("evidence", "")), who)
            return {"ok": True, "openChecks": mechanical.open_checks(led)}
        if action == "check_clearance":
            part_numbers = list(p.get("parts") or [])
            state = led.state()
            by_num = {pt["fields"]["number"]: pt for pt in mechanical.current_parts(state)}
            paths: dict[str, Path] = {}
            for num in part_numbers:
                pt = by_num.get(num)
                if not pt or not pt["fields"].get("file"):
                    raise EngineError(f"Part {num} has no uploaded STEP file.")
                paths[num] = led.root / "mechanics" / pt["fields"]["file"]
            return {"results": geometry.clearance(paths)}
        if action == "create_release":
            return mechanical.create_release(led, str(p.get("recipient", "")), str(p.get("override", "")), who)
        raise EngineError(f"Unknown mechanical action: {action!r}")

    # ---- Electrical (including upsert_net & merge_nets) ----

    def _resolve_component_id(self, state: ProjectState, ref: str) -> str:
        ref = ref.strip()
        if ref in state.records and state.records[ref]["type"] == "component" and state.records[ref]["status"] != "rejected":
            return ref
        low = ref.lower()
        for comp in state.of_type("component"):
            if comp["status"] != "rejected" and comp["fields"].get("part_number", "").strip().lower() == low:
                return comp["id"]
        raise EngineError(f"Component not found: {ref!r}")

    def upsert_net(
        self,
        project_id: str,
        name: str,
        kind: str,
        nominal_v: float | None,
        members: list[dict[str, Any]],
        confirm: bool = True,
        actor: str | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        who = _actor(actor)
        clean_name = name.strip()
        if not clean_name:
            raise EngineError("Net name is required.")
        if kind not in ("power", "ground", "signal", "i2c"):
            raise EngineError("kind must be one of: power, ground, signal, i2c.")
        if kind in ("power", "signal", "i2c") and nominal_v is None:
            raise EngineError(f"{clean_name} ({kind}) needs nominal_v.")
        resolved_members = []
        for m in members:
            cid = self._resolve_component_id(state, str(m.get("component", "")))
            resolved_members.append(
                {
                    "component": cid,
                    "pin": str(m.get("pin", "")).strip(),
                    "role": str(m.get("role", "")).strip(),
                    **({"current_ma": m["current_ma"]} if m.get("current_ma") is not None else {}),
                    **({"address": m["address"]} if m.get("address") is not None else {}),
                    **({"is_controller": bool(m["is_controller"])} if "is_controller" in m else {}),
                }
            )
        # Validate against NetIn Pydantic schema
        try:
            validated = electrical_api.NetIn(name=clean_name, kind=kind, nominal_v=nominal_v, members=resolved_members)
        except Exception as exc:
            raise EngineError(f"Invalid net definition: {exc}") from exc

        superseded: list[str] = []
        for existing in state.of_type("net"):
            if existing["status"] in ("proposed", "confirmed") and existing["fields"]["name"].strip().lower() == clean_name.lower():
                led.append(Actor.system("electrical"), "record.superseded", id=existing["id"])
                superseded.append(existing["id"])
        nid = led.propose(who, "net", **validated.model_dump())
        if confirm:
            led.append(who, "record.confirmed", id=nid)
        return {"id": nid, "name": clean_name, "superseded": superseded, "confirmed": confirm}

    def merge_nets(
        self,
        project_id: str,
        source_names: list[str],
        target_name: str,
        kind: str | None = None,
        nominal_v: float | None = None,
        confirm: bool = True,
        actor: str | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        who = _actor(actor)
        wanted = {s.strip().lower() for s in source_names if s.strip()}
        if not wanted:
            raise EngineError("source_names must list at least one net name or ID to merge.")
        matches = [
            n
            for n in state.of_type("net")
            if n["status"] in ("proposed", "confirmed")
            and (n["id"].lower() in wanted or n["fields"]["name"].strip().lower() in wanted)
        ]
        if not matches:
            raise EngineError(f"No active nets matched: {', '.join(source_names)}")
        merged_kind = kind or matches[0]["fields"]["kind"]
        merged_v = nominal_v if nominal_v is not None else matches[0]["fields"].get("nominal_v")
        dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
        for net in matches:
            for member in net["fields"]["members"]:
                key = (member["component"], str(member["pin"]).strip().lower(), member["role"])
                dedup[key] = dict(member)
        for net in matches:
            led.append(Actor.system("electrical"), "record.superseded", id=net["id"])
        clean_target = target_name.strip() or matches[0]["fields"]["name"]
        # Also supersede any active net already named clean_target
        for net in led.state().of_type("net"):
            if net["status"] in ("proposed", "confirmed") and net["fields"]["name"].strip().lower() == clean_target.lower():
                led.append(Actor.system("electrical"), "record.superseded", id=net["id"])
        nid = led.propose(who, "net", name=clean_target, kind=merged_kind, nominal_v=merged_v, members=list(dedup.values()))
        if confirm:
            led.append(who, "record.confirmed", id=nid)
        return {
            "id": nid,
            "name": clean_target,
            "mergedFrom": [n["fields"]["name"] for n in matches],
            "memberCount": len(dedup),
            "confirmed": confirm,
        }

    async def electrical_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "summary":
            state = led.state()
            v = electrical_api.view(led, state)
            return {
                "components": [
                    {
                        "id": c["id"],
                        "part_number": c["fields"]["part_number"],
                        "role": c["fields"].get("role", ""),
                        "status": c["status"],
                        "owned": bool(c["fields"].get("owned")),
                        "docs": v["documents"].get(c["id"]),
                    }
                    for c in v["components"]
                    if c["status"] != "rejected"
                ],
                "nets": [{"id": n["id"], "status": n["status"], **n["fields"]} for n in v["nets"]],
                "checks": [c for c in v["checks"] if c["status"] in ("fail", "warn", "unknown")],
                "checkCounts": {s: sum(1 for c in v["checks"] if c["status"] == s) for s in ("fail", "warn", "unknown", "pass")},
                "powerTree": v["powerTree"],
                "needs": v["needs"],
                "disputes": v["disputes"],
                "assumptions": v["assumptions"],
                "pendingParameters": sum(1 for r in v["parameters"] if r["status"] == "proposed"),
            }
        if action == "add_component":
            pn = str(p.get("part_number", "")).strip()
            if not pn:
                raise EngineError("part_number is required.")
            cid = led.propose(who, "component", part_number=pn, role=str(p.get("role", "")).strip())
            if p.get("confirm", True):
                led.append(who, "record.confirmed", id=cid)
            return {"id": cid, "part_number": pn, "confirmed": bool(p.get("confirm", True))}
        if action == "extract_limits":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            state = led.state()
            sheets = [d for d in state.of_type("datasheet") if d["fields"]["component"] == cid and documents.doc_kind(d) == "datasheet"]
            if not sheets:
                raise EngineError("Upload or fetch this component's datasheet first.")
            sheet = sheets[-1]
            if not sheet["fields"].get("part_match") and not p.get("override"):
                raise EngineError("Datasheet PDF does not match the part number; pass override=True to force.")
            res = await self._guarded(project_id, datasheets.extract_component(led, self.gateway(led), cid, sheet, led.root / "datasheets" / sheet["fields"]["file"]))
            return {"result": res}
        if action == "extract_facts":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            res = await self._guarded(project_id, devicefacts.extract(led, self.gateway(led), cid))
            return {"result": res}
        if action == "draft_nets":
            return await self._guarded(project_id, electrical_api.design_connections(led, self.gateway(led)))
        if action == "upsert_net":
            return self.upsert_net(
                project_id,
                name=str(p.get("name", "")),
                kind=str(p.get("kind", "")),
                nominal_v=p.get("nominal_v"),
                members=list(p.get("members") or []),
                confirm=bool(p.get("confirm", True)),
                actor=actor,
            )
        if action == "merge_nets":
            return self.merge_nets(
                project_id,
                source_names=list(p.get("source_names") or []),
                target_name=str(p.get("target_name", "")),
                kind=p.get("kind"),
                nominal_v=p.get("nominal_v"),
                confirm=bool(p.get("confirm", True)),
                actor=actor,
            )
        if action == "accept_warning":
            designneeds.accept_warning(led, str(p.get("message", "")), str(p.get("reason", "")), who)
            return {"ok": True, "disputes": designneeds.disputes(led)}
        if action == "waive_need":
            designneeds.waive(led, str(p.get("need_id", "")), str(p.get("reason", "")), who)
            return {"ok": True, "needs": designneeds.view(led)}
        if action == "mark_doc_missing":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            doc, reason = str(p.get("doc", "datasheet")), str(p.get("reason", "")).strip()
            if doc not in documents.DOC_KINDS or len(reason) < 4:
                raise EngineError("Provide valid doc kind and a reason (at least 4 chars).")
            led.append(who, "component.doc_missing", id=cid, doc=doc, reason=reason[:300])
            return {"ok": True, "component": cid, "doc": doc}
        if action == "mark_no_datasheet":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            designneeds.mark_no_datasheet(led, cid, str(p.get("reason", "")), who)
            return {"ok": True, "component": cid}
        if action == "set_variant":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            text = str(p.get("text", "")).strip()
            if len(text) < 3:
                raise EngineError("Variant description must be at least 3 characters.")
            led.append(who, "component.variant", id=cid, text=text[:300])
            return {"ok": True, "component": cid, "variant": text}
        if action == "mark_owned":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            designneeds.mark_owned(led, cid, who)
            return {"ok": True, "component": cid}
        if action == "ack_packet":
            itf.acknowledge(led, str(p.get("packet", "")), str(p.get("consumer", "")), who)
            return {"ok": True}
        raise EngineError(f"Unknown electrical action: {action!r}")

    # ---- Software & Simulation ----

    async def software_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "summary":
            devs = firmware.devices(led.root)
            return {
                "devices": [
                    {
                        "name": d,
                        "isComputer": firmware.is_computer(led.root, d),
                        "autotest": software.autotest_allowed(led, d),
                        "files": [f["path"] for f in firmware.scan_workspace(led.root, d)],
                    }
                    for d in devs
                ],
                "simulationRuns": simruns.runs(led.root),
            }
        if action == "set_autotest":
            device = str(p.get("device", "")).strip()
            allowed = bool(p.get("allowed", True))
            if not device:
                raise EngineError("device is required.")
            software.allow_autotest(led, device, allowed, who)
            return {"device": device, "autotest": allowed}
        if action == "build":
            device = str(p.get("device", "")).strip()
            if not device:
                raise EngineError("device is required.")
            res = await asyncio.to_thread(firmware.build_and_track, led, led.root, device)
            return {"device": device, "build": res}
        if action == "run_tests":
            device = str(p.get("device", "")).strip()
            if not device:
                raise EngineError("device is required.")
            res = await asyncio.to_thread(software.run_tests, led, led.root, device, True, who)
            return {"device": device, "result": res}
        if action == "run_bench":
            device = str(p.get("device", "")).strip()
            if not device:
                raise EngineError("device is required.")
            res = await asyncio.to_thread(bench.run, led.root, device)
            ci.record(led, f"Bench:{device}", bench.fingerprint(led.root, device), *ci.bench_outcome(res))
            return {"device": device, "bench": res}
        if action == "simulation_runs":
            return {"runs": simruns.runs(led.root)}
        raise EngineError(f"Unknown software action: {action!r}")

    # ---- Procurement ----

    def procurement_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "summary":
            state = led.state()
            parts = mechanical.current_parts(state)
            curr = designneeds.currency(led)
            return {
                "currency": curr,
                "rollup": mechanical.rollup(led, state),
                "toBuy": designneeds.to_buy(state, parts),
                "estimatedTotal": designneeds.estimated_total(state, parts, curr),
                "prices": designneeds.prices(state),
                "orders": procurement.orders_view(state),
                "notOnOrder": designneeds.not_on_order(state, parts),
            }
        if action == "set_budget":
            kind = str(p.get("kind", "cost")).strip()
            limit = float(p["limit"])
            if kind not in ("cost", "mass_g") or limit <= 0:
                raise EngineError("kind must be 'cost' or 'mass_g' and limit > 0.")
            extra = {"currency": str(p.get("currency", "USD")).upper()} if kind == "cost" else {}
            led.append(who, "budget.set", budget=kind, limit=limit, **extra)
            return {"ok": True, "budget": kind, "limit": limit, **extra}
        if action == "add_order":
            oid = procurement.add_order(
                led,
                {
                    "supplier": str(p.get("supplier", "")).strip(),
                    "items": str(p.get("items", "")).strip(),
                    "buyer": str(p.get("buyer", "")).strip(),
                    "funding": str(p.get("funding", "")).strip(),
                    "order_date": str(p.get("order_date", "")).strip(),
                    "currency": str(p.get("currency", "USD")).strip(),
                    "total": p.get("total"),
                    "duties": p.get("duties"),
                },
                who,
            )
            return {"id": oid, "orders": procurement.orders_view(led.state())}
        if action == "mark_arrived":
            oid = str(p.get("order_id", "")).strip()
            if not oid:
                raise EngineError("order_id is required.")
            led.append(who, "order.arrived", id=oid)
            return {"ok": True, "order_id": oid}
        raise EngineError(f"Unknown procurement action: {action!r}")

    # ---- Changes ----

    def changes_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "list":
            return {"changes": changes.view(led)}
        if action == "propose":
            created = changes.propose(
                led,
                str(p.get("title", "")),
                str(p.get("why", "")),
                str(p.get("kind", "other")),
                str(p.get("target", "")),
                dict(p.get("details") or {}),
                who,
            )
            return {"change": created}
        cid = str(p.get("change_id", "")).strip()
        if action == "approve":
            changes.approve(led, cid, str(p.get("reason", "")), who)
            return {"ok": True, "changes": changes.view(led)}
        if action == "reject":
            changes.reject(led, cid, str(p.get("reason", "")), who)
            return {"ok": True, "changes": changes.view(led)}
        if action == "reopen":
            changes.reopen(led, cid, who)
            return {"ok": True, "changes": changes.view(led)}
        raise EngineError(f"Unknown changes action: {action!r}")

    # ---- Tests & Requirements Traceability ----

    def tests_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "summary":
            return traceability.view(led)
        if action == "approve_all":
            traceability.approve_all(led, who)
            return traceability.view(led)
        if action == "accept_proposal":
            traceability.accept_proposal(led, str(p.get("proposal_id", "")), who)
            return traceability.view(led)
        if action == "dismiss_proposal":
            traceability.dismiss_proposal(led, str(p.get("proposal_id", "")), str(p.get("reason", "Dismissed.")), who)
            return traceability.view(led)
        if action == "record_result":
            raw = p.get("value")
            value = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
            traceability.record_result(led, str(p.get("test_id", "")), value, str(p.get("outcome", "")), str(p.get("evidence", "")), who)
            return traceability.view(led)
        if action == "clarify":
            traceability.clarify(led, str(p.get("key", "")), str(p.get("answer", "")), who)
            return traceability.view(led)
        raise EngineError(f"Unknown tests action: {action!r}")

    # ---- Files ----

    def list_files(self, project_id: str, path: str = "") -> dict[str, Any]:
        led = self.ledger(project_id)
        try:
            return files.listing(led.root, path)
        except files.FilesError as exc:
            raise EngineError(str(exc)) from exc

    def read_file(self, project_id: str, path: str, start: int = 0, max_chars: int = 24000) -> dict[str, Any]:
        led = self.ledger(project_id)
        try:
            target = files.inside(led.root, path)
        except files.FilesError as exc:
            raise EngineError(str(exc)) from exc
        if target.is_dir():
            return self.list_files(project_id, path)
        size = target.stat().st_size
        suffix = target.suffix.lower()
        if suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".stl", ".pdf", ".zip", ".bin", ".elf", ".o"):
            return {"path": path, "size": size, "kind": "binary", "absolutePath": str(target)}
        raw = target.read_text(encoding="utf-8", errors="replace")
        chunk = raw[start : start + max_chars]
        return {
            "path": path,
            "size": size,
            "kind": "text",
            "start": start,
            "end": start + len(chunk),
            "truncated": start + len(chunk) < len(raw),
            "content": chunk,
        }

    # ---- Control & App-Level ----

    def close_asks(self, project_id: str | None = None, ask_ids: list[str] | None = None, reason: str = "Closed.", actor: str | None = None) -> dict[str, Any]:
        who = _actor(actor)
        open_asks = reception.asks(self.app_ledger, project_id or "")
        targets = [a for a in open_asks if (not ask_ids or a["id"] in ask_ids) and (not project_id or a["project"] == project_id)]
        closed = []
        for ask in targets:
            self.app_ledger.append(who, "service.ask_closed", id=ask["id"], reason=reason.strip()[:400])
            closed.append(ask["id"])
        return {"closed": closed, "closedCount": len(closed)}

    def control_project(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        led = self.ledger(project_id)
        who = _actor(actor)
        p = params or {}
        if action == "pause":
            led.append(who, "hq.paused", paused=True)
            return {"paused": True}
        if action == "resume":
            led.append(who, "hq.paused", paused=False)
            return {"paused": False}
        if action == "retry":
            hq.retry(led, who)
            return {"retried": True}
        if action == "set_limit":
            usd = float(p["usd"])
            if usd <= 0:
                raise EngineError("usd must be positive.")
            led.append(who, "limit.changed", usd=usd)
            return {"limitUsd": usd}
        if action == "waive_research":
            hq.waive_research(led, str(p.get("reason", "")), who)
            return {"waived": True}
        if action == "save":
            workspace.commit(led.root, str(p.get("message", "Save project")))
            return {"git": workspace.status(led.root)}
        if action == "handoff":
            saved = workspace.write_handoff(led.root, led.state(), led)
            return {"file": str(saved.relative_to(led.root))}
        if action == "close_asks":
            return self.close_asks(project_id, p.get("ask_ids"), str(p.get("reason", "Closed via control.")), actor)
        if action == "set_scope":
            designneeds.set_scope(led, bool(p.get("simulation_first")), str(p.get("reason", "")), who)
            return {"simulation_first": designneeds.simulation_first(led)}
        if action == "set_shape":
            shape.set_shape(led, p.get("team"), p.get("gates"), str(p.get("reason", "Updated shape.")), who)
            return shape.view(led)
        if action == "disconnect":
            off = bool(p.get("off", True))
            if off:
                led.append(who, "hq.paused", paused=True)
            self.app_ledger.append(who, "project.disconnected", id=project_id, off=off)
            return {"id": project_id, "disconnected": off}
        if action == "provider_status":
            out = {}
            for pid, info in prov.PROVIDERS.items():
                key, source = prov.find_key(self.secret_store, info["key"])
                out[pid] = {"name": info["name"], "configured": bool(key), "source": source}
            return {"providers": out}
        raise EngineError(f"Unknown control action: {action!r}")

    # ---- External Connections (Fusion MCP, GitHub, supplier APIs, etc.) ----

    async def connections_action(
        self,
        project_id: str | None,
        action: str,
        params: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        who = _actor(actor)
        p = params or {}
        if action == "list":
            return {
                "connections": [
                    {
                        "id": c["id"],
                        "state": c["state"],
                        "name": (c.get("approved") or c.get("proposed") or {}).get("name"),
                        "departments": (c.get("approved") or c.get("proposed") or {}).get("departments", []),
                        "operations": [o["name"] for o in (c.get("approved") or {}).get("operations", [])],
                        "last": c.get("last"),
                    }
                    for c in self.cloud_store.listing()
                ],
                "trusts": self.cloud_store.trusts(),
            }
        if action == "requests":
            only_waiting = p.get("only_waiting", True) is not False
            reqs = self.cloud_store.requests()
            if project_id:
                reqs = [r for r in reqs if r.get("project") == project_id]
            if only_waiting:
                reqs = [r for r in reqs if r.get("status") == "waiting"]
            return {"requests": reqs}
        if action == "call":
            conn_id = str(p.get("connection", "")).strip()
            op = str(p.get("operation", "")).strip()
            call_params = dict(p.get("params") or {})
            allow_writes = bool(p.get("allow_writes", False))
            try:
                return await self.cloud_store.call(conn_id, op, call_params, who, project_id or "", allow_writes=allow_writes)
            except cloud.CloudError as exc:
                raise EngineError(str(exc)) from exc
        if action in ("approve_write", "reject_write"):
            req_id = str(p.get("request_id", "")).strip()
            approve = action == "approve_write"
            reason = str(p.get("reason", "")).strip()
            req = next((r for r in self.cloud_store.requests() if r.get("request") == req_id), None)
            try:
                result = await self.cloud_store.decide_write(req_id, approve, reason, who)
            except cloud.CloudError as exc:
                raise EngineError(str(exc)) from exc
            if req and req.get("project") and (self.root / req["project"]).is_dir() and req.get("department") in hq.DEPARTMENTS:
                import json as _json

                reply = _json.dumps(result.get("data"), default=str)[:6000] if approve else ""
                text = (
                    f"The caller {'approved' if approve else 'rejected'} your request to run {req['operation']} on {req['id']}."
                    + (f" Reason: {reason}" if not approve and reason else "")
                    + (f" It {'worked' if result.get('ok') else 'failed'}: {result.get('error') or reply}" if approve else "")
                    + " Carry on with your work."
                )
                hq.queue_followup(self.ledger(req["project"]), req["department"], text)
                if approve and p.get("trust"):
                    self.cloud_store.set_trust(req["id"], req["operation"], req["project"], req["department"], True, who)
            return {"request_id": req_id, "approved": approve, "result": result}
        if action == "set_trust":
            conn_id = str(p.get("connection", "")).strip()
            op = str(p.get("operation", "")).strip()
            dept = str(p.get("department", "")).strip()
            if not (conn_id and op and dept and project_id):
                raise EngineError("connection, operation, department, and project_id are required.")
            self.cloud_store.set_trust(conn_id, op, project_id, dept, bool(p.get("on", True)), who)
            return {"ok": True, "trusts": self.cloud_store.trusts()}
        raise EngineError(f"Unknown connections action: {action!r}")
