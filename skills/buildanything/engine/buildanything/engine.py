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
    mcp_bridges,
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


def agent_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """Coding agents spell parameters several ways (requestId, request, request_id). Fills in the snake_case spelling and
    the with/without "_id" twin when it's missing, so one wording mistake doesn't fail a call. Never overwrites a key."""
    out = dict(params or {})
    for key, value in list(out.items()):
        snake = re.sub(r"(?<=[a-z0-9])([A-Z])", lambda m: "_" + m.group(1), key).lower()
        out.setdefault(snake, value)
        if isinstance(value, str):
            twin = snake[:-3] if snake.endswith("_id") else f"{snake}_id"
            if twin and twin != "_id":
                out.setdefault(twin, value)
    return out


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
        gate_profile: str | None = None,
        builder_mode: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        from . import workflow as wf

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
        patch: dict[str, Any] = {}
        if gate_profile:
            patch["gate_profile"] = gate_profile
        if builder_mode:
            patch["builder_mode"] = builder_mode
        if patch:
            try:
                wf.set_project_policy(led, self.app_ledger, patch, who)
            except wf.WorkflowError as exc:
                raise EngineError(str(exc)) from exc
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
        spend_events = [e["data"] for e in events if e["kind"] == "spend.recorded"]
        total_in = sum(int(d.get("input", 0) or 0) for d in spend_events)
        total_cached = sum(int(d.get("cached", 0) or 0) for d in spend_events)
        last_spend = spend_events[-1] if spend_events else None
        telemetry = {
            "spendByArea": {k: round(v, 4) for k, v in sorted(state.spend_by_area.items())},
            "totalRequests": sum(int(d.get("requests", 0) or 0) for d in spend_events),
            "cacheHitRate": round(total_cached / total_in, 3) if total_in > 0 else 0.0,
            "lastRun": (
                {
                    "agent": last_spend.get("agent"),
                    "area": last_spend.get("area"),
                    "tier": last_spend.get("tier"),
                    "model": last_spend.get("model"),
                    "usd": round(float(last_spend.get("usd", 0.0)), 6),
                    "requests": int(last_spend.get("requests", 0) or 0),
                }
                if last_spend
                else None
            ),
        }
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
            "gateProfile": self._gate_profile(led),
            "builderMode": self._builder_mode(led),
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
            "telemetry": telemetry,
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

    def list_pending_records(
        self,
        project_id: str,
        record_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """List proposed records with IDs, summaries, verified flags, and fields so callers can selectively confirm or reject."""
        led = self.ledger(project_id)
        state = led.state()
        wanted = tuple(record_types) if record_types else CONFIRMABLE_TYPES
        unknown = [t for t in wanted if t not in CONFIRMABLE_TYPES]
        if unknown:
            raise EngineError(f"Unknown record types: {', '.join(unknown)}. Valid: {', '.join(CONFIRMABLE_TYPES)}")
        verdicts = devicefacts.review(led, state) if "device_fact" in wanted else {}
        bulk_ids = {c["id"] for c in designneeds.bulk_confirmable(state)} if "component" in wanted else set()
        items: list[dict[str, Any]] = []
        for rtype in wanted:
            for rec in state.of_type(rtype, "proposed"):
                f = rec["fields"]
                verified: bool | None = True
                if rtype == "parameter":
                    verified = bool(f.get("value_on_page"))
                    summary = f"{f.get('kind', '')} {f.get('label', '')}: min={f.get('min')} typ={f.get('typ')} max={f.get('max')} {f.get('unit', '')}".strip()
                elif rtype == "component":
                    verified = rec["id"] in bulk_ids
                    summary = f"{f.get('part_number', '')} — {f.get('role', '')}".strip(" —")
                elif rtype == "part_proposal":
                    summary = f"{f.get('number', '')} {f.get('name', '')} ({f.get('material', '')}, {f.get('process', '')})".strip()
                elif rtype == "device_fact":
                    verdict = (verdicts.get(rec["id"]) or {}).get("verdict", "")
                    verified = verdict != "needs_you"
                    summary = f"{f.get('key', '')}={f.get('value', '')} ({verdict or 'pending'})"
                elif rtype == "net":
                    summary = f"{f.get('name', '')} ({f.get('kind', '')}, {f.get('nominal_v')}V, {len(f.get('members') or [])} pins)"
                elif rtype == "requirement":
                    summary = f"{f.get('key', '')}: {str(f.get('text', ''))[:120]}"
                elif rtype == "task":
                    summary = f"{f.get('key', '')} [{f.get('department', '')}]: {f.get('title', '')}"
                elif rtype == "claim":
                    summary = str(f.get("statement", ""))[:160]
                elif rtype == "test":
                    summary = f"{f.get('key', '')}: {f.get('title', '')}"
                else:
                    summary = str(f)[:160]
                items.append({"id": rec["id"], "type": rtype, "summary": summary, "verified": verified, "fields": f})
        # Findings aren't confirmed but decided (decide_findings); list the undecided ones so their IDs are at hand.
        findings = [{"id": x["id"], "severity": x["fields"].get("severity"), "safety": x["fields"].get("safety"), "kind": x["fields"].get("kind"),
                     "text": x["fields"].get("text"), "related": x["fields"].get("related")}
                    for x in state.of_type("finding", "proposed") if not x.get("decision") and x["fields"].get("text") != "No problems found."]
        return {"projectId": project_id, "count": len(items), "records": items, "undecidedFindings": findings}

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
        max_usd: float | None = None,
    ) -> dict[str, Any]:
        led = self.ledger(project_id)
        before_count = len(led.events())
        drive = await hq.advance(
            led,
            self.gateway(led),
            self.services,
            guard=lambda work: self._guarded(project_id, work),
            immediate=immediate,
            max_steps=max_steps,
            wait_for_other=True,  # Mission Control may already be driving: wait for its run instead of starting a second one
            who=f"CLI/MCP (pid {os.getpid()})",
            max_usd=max_usd,
        )
        new_events = led.events()[before_count:]
        finished = [e["data"]["step"] for e in new_events if e["kind"] == "hq.finished"]
        failed = [{"step": e["data"]["step"], "message": e["data"].get("message", ""), "department": e["data"].get("department")} for e in new_events if e["kind"] == "hq.failed"]
        return {
            "drove": drive.get("drove"),
            "driver": drive.get("driver"),
            "roundSpentUsd": drive.get("spentUsd"),
            "stoppedAtCap": drive.get("stoppedAtCap", False),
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

    def reject_records(self, project_id: str, ids: list[str], actor: str | None = None, reason: str = "") -> dict[str, Any]:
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
                led.append(who, "record.rejected", id=rid, **({"reason": reason.strip()[:1500]} if reason.strip() else {}))
            rejected.append({"id": rid, "type": rec["type"]})
        return {"rejected": rejected, "skipped": skipped, "rejectedCount": len(rejected)}

    def retire_records(
        self,
        project_id: str,
        ids: list[str],
        reason: str,
        change_id: str = "",
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Supersede obsolete confirmed/proposed records (such as parts or components dropped by an approved change)."""
        led = self.ledger(project_id)
        who = _actor(actor)
        clean_reason = reason.strip()
        if len(clean_reason) < 6:
            raise EngineError("Provide a reason (at least 6 characters) for retiring records.")
        state = led.state()
        retired: list[str] = []
        skipped: list[dict[str, str]] = []
        for rid in ids:
            rec = state.records.get(rid)
            if not rec:
                skipped.append({"id": rid, "reason": "not found"})
                continue
            if rec["status"] in ("superseded", "rejected"):
                skipped.append({"id": rid, "reason": f"already {rec['status']}"})
                continue
            extra = {"change_id": change_id.strip()} if change_id.strip() else {}
            led.append(who, "record.superseded", id=rid, reason=clean_reason[:400], **extra)
            retired.append(rid)
        return {"retired": retired, "skipped": skipped, "retiredCount": len(retired), "status": self.status_snapshot(project_id)}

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
        max_turns: int | None = None,
        tier: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        if department not in hq.DEPARTMENTS:
            raise EngineError(f"Unknown department {department!r}. Choose from: {', '.join(hq.DEPARTMENTS)}")
        if not message.strip():
            raise EngineError("message is required.")
        if tier is not None and tier not in ("Fast", "Standard", "Deep"):
            raise EngineError("tier must be one of: Fast, Standard, Deep.")
        led = self.ledger(project_id)
        if command_type:
            ctype = command_type.strip().upper()
            if ctype not in ("RECHECK", "TASK"):
                raise EngineError("command_type must be RECHECK or TASK.")
            led.append(_actor(actor), "command.person", department=department, type=ctype, reason=message.strip()[:2000])
            return {"queued": True, "department": department, "type": ctype, "status": self.status_snapshot(project_id)}
        await self._guarded(
            project_id,
            hq.talk_to_department(led, self.gateway(led), department, message.strip(), self.services, max_turns=max_turns, tier=tier),
        )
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
        if action == "link_cad":  # a part modelled in an outside CAD tool (Fusion, SolidWorks, ...), with what was checked
            from . import headquarters as hq

            text = hq.link_cad_tool(led)(str(p.get("part_number", p.get("part", ""))), str(p.get("tool", "")), str(p.get("reference", "")), str(p.get("evidence", "")))
            return {"ok": text.startswith("Recorded"), "message": text}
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
                    **({"refdes": str(m["refdes"]).strip()} if m.get("refdes") else {}),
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
        dedup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for net in matches:
            for member in net["fields"]["members"]:
                key = (member["component"], (member.get("refdes") or "").strip().upper(), str(member["pin"]).strip().lower(), member["role"])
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
        if action == "attach_datasheet_url":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            url = str(p.get("url", "")).strip()
            kind = str(p.get("kind", "datasheet")).strip() or "datasheet"
            if not url:
                raise EngineError("url is required.")
            if kind not in documents.DOC_KINDS:
                raise EngineError(f"Unknown kind {kind!r}. Choose from: {', '.join(documents.DOC_KINDS)}")
            try:
                raw_pdf = await asyncio.to_thread(datasheets.fetch_pdf, url)
                filename = url.rsplit("/", 1)[-1][:120] or "document.pdf"
                saved = datasheets.save_pdf(led, cid, raw_pdf, filename, kind, who, source_url=url, fetched_by=who.name)
            except Exception as exc:
                raise EngineError(f"Failed to attach datasheet from URL: {exc}") from exc
            return {"ok": True, "component": cid, "saved": saved}
        if action == "attach_datasheet_file":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            file_path = Path(str(p.get("file_path", "")).strip())
            kind = str(p.get("kind", "datasheet")).strip() or "datasheet"
            if not file_path.is_file():
                raise EngineError(f"Datasheet file not found: {file_path}")
            if kind not in documents.DOC_KINDS:
                raise EngineError(f"Unknown kind {kind!r}. Choose from: {', '.join(documents.DOC_KINDS)}")
            try:
                saved = datasheets.save_pdf(led, cid, file_path.read_bytes(), file_path.name[:120], kind, who, fetched_by=who.name)
            except Exception as exc:
                raise EngineError(f"Failed to attach datasheet file: {exc}") from exc
            return {"ok": True, "component": cid, "saved": saved}
        if action == "retire_component":
            cid = self._resolve_component_id(led.state(), str(p.get("component", "")))
            return self.retire_records(project_id, [cid], str(p.get("reason", "")), str(p.get("change_id", "")), actor=actor)
        if action == "list_packets":
            return {"packets": itf.packets(led.state()), "unwired": itf.unwired(led.root, led.state())}
        if action == "upsert_packet":
            definition = dict(p.get("packet") or {})
            if not definition:
                raise EngineError("packet definition object is required.")
            try:
                saved = itf.save_packet(led, definition, who, reason=str(p.get("reason", "")))
                itf.regenerate(led.root, led.state())
            except itf.InterfaceError as exc:
                raise EngineError(str(exc)) from exc
            return {"ok": True, "packet": saved}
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
            test_filter = str(p.get("test_filter", "")).strip()
            res = await asyncio.to_thread(software.run_tests, led, led.root, device, True, who, 120, test_filter)
            return {"device": device, "result": res}
        if action == "run_bench":
            device = str(p.get("device", "")).strip()
            if not device:
                raise EngineError("device is required.")
            res = await asyncio.to_thread(bench.run, led.root, device)
            ci.record(led, f"Bench:{device}", bench.fingerprint(led.root, device), *ci.bench_verdict(led, device, res))
            return {"device": device, "bench": res}
        if action == "run_host_tests":
            from . import hosttests

            device = str(p.get("device", "")).strip()
            try:
                res = await asyncio.to_thread(hosttests.run, led.root, device, p.get("only") or "")
            except hosttests.HostTestError as exc:
                raise EngineError(str(exc)) from exc
            hosttests.record(led, device, res)
            return {"device": device, **res}
        if action == "simulation_runs":
            return {"runs": simruns.runs(led.root)}
        if action == "list_packets":
            return {"packets": itf.packets(led.state()), "unwired": itf.unwired(led.root, led.state())}
        if action == "upsert_packet":
            definition = dict(p.get("packet") or {})
            if not definition:
                raise EngineError("packet definition object is required.")
            try:
                saved = itf.save_packet(led, definition, who, reason=str(p.get("reason", "")))
                itf.regenerate(led.root, led.state())
            except itf.InterfaceError as exc:
                raise EngineError(str(exc)) from exc
            return {"ok": True, "packet": saved}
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
                "money": designneeds.money_view(led, state, parts),
            }
        if action == "set_budget":
            kind = str(p.get("kind", "cost")).strip()
            limit = float(p.get("limit", p.get("usd", p.get("amount", 0))) or 0)
            if kind not in ("cost", "mass_g", "owned_cost") or limit <= 0:
                raise EngineError("kind must be 'cost' (still to buy), 'owned_cost' (already paid for owned parts) or 'mass_g', and limit > 0.")
            extra = {"currency": str(p.get("currency", "USD")).upper()} if kind in ("cost", "owned_cost") else {}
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
        cid = str(p.get("change_id") or p.get("id") or "").strip()  # like connections, either name works
        if not cid:
            raise EngineError("Give the change's change_id (or id), as changes list shows it.")
        if action == "review":
            if str(p.get("code") or "") != changes.reading_code(led, cid):
                raise EngineError("The code doesn't match this change as it stands. Give the reviewer the change from changes list, and pass back the code they read there.")
            found = {k: p[k] for k in ("recommendation", "summary", "risks", "missed", "conflicts_with") if k in p}
            changes.file_review(led, cid, str(p.get("by") or ""), str(p.get("model") or ""), p.get("same_vendor"), found, Actor.agent("cobuilder"))
            return {"ok": True, "changes": changes.view(led)}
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
        if action in ("rewrite_test", "keep_test"):  # an outdated test: retire it so a new one is planned, or say it still fits
            (traceability.rewrite_test if action == "rewrite_test" else traceability.keep_test)(led, str(p.get("test_id", "")), who)
            return traceability.view(led)
        if action == "to_review":  # the exact text a reviewer reads, with a code for each test
            return traceability.to_review(led, [str(k) for k in p.get("test_keys") or []])
        if action == "review":
            try:
                traceability.review(led, str(p.get("test_key") or ""), str(p.get("by") or ""), str(p.get("model") or ""), p.get("same_vendor"),
                                    str(p.get("verdict") or ""), str(p.get("notes") or ""), Actor.agent("cobuilder"), code=str(p.get("code") or ""))
            except traceability.TraceError as exc:
                raise EngineError(str(exc)) from exc
            return traceability.view(led)
        if action in ("blocked", "set_proof"):
            from . import proof

            try:
                if action == "blocked":  # the test couldn't be carried out: neither a pass nor a failure
                    traceability.block(led, str(p.get("test_key") or ""), str(p.get("reason") or ""), Actor.agent("cobuilder"))
                else:
                    proof.require(led, str(p.get("key") or ""), p.get("proof_needed"), Actor.agent("cobuilder"))
            except (traceability.TraceError, proof.ProofError) as exc:
                raise EngineError(str(exc)) from exc
            return traceability.view(led)
        if action == "propose_result":
            from . import autoconfirm

            raw = p.get("value")
            value = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
            try:
                prop = traceability.propose_result(led, str(p.get("test_key") or p.get("key") or ""), value, str(p.get("outcome", "")), str(p.get("evidence", "")),
                                                   list(p.get("files") or []), Actor.agent("cobuilder"), evidence_events=list(p.get("evidence_events") or []), facts_used=p.get("facts"), harmless=str(p.get("harmless") or ""))
            except traceability.TraceError as exc:
                raise EngineError(str(exc)) from exc
            auto = autoconfirm.result_sweep(led)
            mine = next((a for a in auto if a["proposal"] == prop), None)
            return {"proposal": prop, "recorded": bool(mine), "outcome": mine["outcome"] if mine else None,
                    "why": mine["why"] if mine else "Waits for the person: auto-recording needs the advisory/rapid profile, a design-stage test, and cited tool-output events (ci.result, cobuilder.test_result, conn.write_result) that show the result."}
        raise EngineError(f"Unknown tests action: {action!r}")

    # ---- Outside facts ----

    def facts_action(self, project_id: str, action: str, params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        from . import facts

        led = self.ledger(project_id)
        p = params or {}
        try:
            if action == "list":
                return facts.listing(led)
            if action == "find":
                return facts.find(led, str(p.get("source") or ""), p.get("words"))
            if action == "add":
                return facts.add(led, p, Actor.agent("cobuilder"))
        except facts.FactError as exc:
            raise EngineError(str(exc)) from exc
        raise EngineError(f"Unknown facts action: {action!r}")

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

    # ---- Inbox: everything waiting for a person, one id each ----

    def _inbox(self, project_id: str) -> dict[str, Any]:
        led = self.ledger(project_id)
        state = led.state()
        items: list[dict[str, Any]] = []
        pending = self.list_pending_records(project_id)
        for r in pending["records"]:
            items.append({"id": r["id"], "kind": "record", "type": r["type"], "summary": r["summary"], "verified": r["verified"],
                          "decisions": ["approve", "reject"]})
        for f in pending["undecidedFindings"]:
            items.append({"id": f["id"], "kind": "finding", "type": f.get("kind"), "summary": f.get("text"), "severity": f.get("severity"),
                          "decisions": ["fix", "accept", "later", "dismiss"]})
        for q in self.status_snapshot(project_id).get("openQuestions", []):
            items.append({"id": q["id"], "kind": "question", "type": q.get("from"), "summary": q.get("question"), "decisions": ["answer"]})
        for w in self.cloud_store.requests():
            if w.get("status") == "waiting" and w.get("project") == project_id:
                items.append({"id": w["request"], "kind": "write", "type": w.get("operation"), "summary": f"{w.get('id')}.{w.get('operation')}: {w.get('why', '')}"[:300],
                              "department": w.get("department"), "at": w.get("at"), "decisions": ["approve", "reject"]})
        for ask in reception.asks(self.app_ledger, project_id):
            if ask.get("project") == project_id:
                items.append({"id": ask["id"], "kind": "tool_ask", "type": ask.get("department"), "summary": f"{ask.get('capability', '')}: {ask.get('why', '')}"[:300],
                              "at": ask.get("at"), "decisions": ["close"]})
        from . import changes as changes_mod

        for c in changes_mod.view(led):
            if c.get("status") == "open":
                review = c.get("review") or {}
                head = f"Change {c.get('number')}: {c.get('title', '')}. " + ("" if review else "(Waiting for Headquarters' independent review before you can decide.) ")
                items.append({"id": c["id"], "kind": "change", "type": c.get("kind"), "summary": (head + str(c.get("why", "")))[:300],
                              "details": c.get("details"), "recommendation": review.get("recommendation"), "decisions": ["approve", "reject"] if review else []})
        for name, e in state.packets.items():
            for consumer in e["packet"]["consumers"]:
                if consumer not in e["acks"]:
                    items.append({"id": f"ack:{name}:{consumer}", "kind": "ack", "type": name,
                                  "summary": f"{consumer} accepts message {name} v{e['major']}.{e['minor']}", "decisions": ["approve"]})
        counts: dict[str, int] = {}
        for it in items:
            counts[it["kind"]] = counts.get(it["kind"], 0) + 1
        from . import autoconfirm

        return {"projectId": project_id, "count": len(items), "counts": counts, "items": items,
                "autoConfirmed": autoconfirm.recent(led),
                "autoConfirmNote": "Confirmed automatically because a deterministic check verified them; decide 'undo' on any id to reject it."}

    async def inbox_action(self, project_id: str, action: str = "list", params: dict[str, Any] | None = None, actor: str | None = None) -> dict[str, Any]:
        """One place for everything waiting on a person. list -> items with id, kind and allowed decisions.
        decide -> {"decisions": [{"id": ..., "decision": approve|reject|accept|dismiss|answer|close, "answer"/"reason": ...}]}
        (or a single {"id", "decision"}). Each item is routed to the call that owns it, so nothing needs a separate tool."""
        p = params or {}
        if action == "list":
            out = self._inbox(project_id)
            kinds = p.get("kinds")
            if kinds:
                out["items"] = [i for i in out["items"] if i["kind"] in kinds]
            return out
        if action != "decide":
            raise EngineError("inbox actions: list, decide.")
        decisions = p.get("decisions") or ([{k: v for k, v in p.items()}] if p.get("id") else [])
        if not decisions:
            raise EngineError('Give decisions: [{"id": ..., "decision": ...}].')
        snapshot = self._inbox(project_id)
        by_id = {i["id"]: i for i in snapshot["items"]}
        for auto in snapshot["autoConfirmed"]:
            by_id.setdefault(auto["id"], {"id": auto["id"], "kind": "auto_confirmed", "decisions": ["undo"]})
        results: list[dict[str, Any]] = []
        for d in decisions:
            item_id, choice = str(d.get("id", "")), str(d.get("decision", "")).lower()
            item = by_id.get(item_id)
            if not item:
                results.append({"id": item_id, "ok": False, "error": "Not waiting in this project's inbox (already decided, or a wrong id)."})
                continue
            if choice not in item["decisions"]:
                results.append({"id": item_id, "ok": False, "error": f"{item['kind']} takes: {', '.join(item['decisions'])}."})
                continue
            reason = str(d.get("reason") or d.get("answer") or "").strip()
            try:
                kind = item["kind"]
                if kind == "record":
                    if choice == "approve":
                        self.confirm_records(project_id, ids=[item_id], only_verified=False, actor=actor)
                    else:
                        self.reject_records(project_id, [item_id], actor=actor, reason=reason)
                elif kind == "finding":
                    self.decide_findings(project_id, [{"id": item_id, "decision": choice, "reason": reason or "Decided from the inbox."}], actor=actor)
                elif kind == "question":
                    if not reason:
                        raise EngineError("Give the answer.")
                    self.answer_questions(project_id, [{"request_id": item_id, "answer": reason}], actor=actor)
                elif kind == "write":
                    await self.connections_action(project_id, "approve_write" if choice == "approve" else "reject_write", {"request_id": item_id, "reason": reason}, actor=actor)
                elif kind == "auto_confirmed":
                    self.ledger(project_id).append(_actor(actor), "record.rejected", id=item_id, reason=reason or "Undone from the inbox.")
                elif kind == "tool_ask":
                    self.close_asks(project_id, [item_id], reason=reason or "Closed from the inbox.", actor=actor)
                elif kind == "change":
                    from . import changes as changes_mod

                    (changes_mod.approve if choice == "approve" else changes_mod.reject)(self.ledger(project_id), item_id, reason or f"Decided from the inbox ({choice}).", _actor(actor))
                elif kind == "ack":
                    from . import interfaces as itf

                    _ack, name, consumer = item_id.split(":", 2)
                    itf.acknowledge(self.ledger(project_id), name, consumer, _actor(actor))
                results.append({"id": item_id, "ok": True, "decision": choice})
            except Exception as exc:  # noqa: BLE001 - one item's problem doesn't stop the rest
                results.append({"id": item_id, "ok": False, "error": str(getattr(exc, "detail", "") or exc)})
        left = self._inbox(project_id)
        return {"results": results, "ok": sum(r["ok"] for r in results), "failed": sum(not r["ok"] for r in results), "left": left["count"], "counts": left["counts"]}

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
        if action == "add_department":
            dept = str(p.get("department", "")).strip()
            try:
                shape.add_department(led, dept, str(p.get("reason", f"Added {dept}.")), who)
            except shape.ShapeError as exc:
                raise EngineError(str(exc)) from exc
            return shape.view(led)
        if action == "remove_department":
            dept = str(p.get("department", "")).strip()
            try:
                shape.remove_department(led, dept, str(p.get("reason", "")), who)
            except shape.ShapeError as exc:
                raise EngineError(str(exc)) from exc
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
            rows = []
            for c in self.cloud_store.listing():
                m_dict = c.get("approved") or c.get("proposed") or {}
                m_obj = self.cloud_store.approved(c["id"])
                rows.append({
                    "id": c["id"],
                    "state": c["state"],
                    "kind": m_dict.get("kind", "api"),
                    "name": m_dict.get("name"),
                    "summary": m_dict.get("summary", ""),
                    "departments": m_dict.get("departments", []),
                    "operations": [
                        {"name": o["name"], "writes": bool(o.get("writes")), "description": o.get("description", "")}
                        for o in (c.get("approved") or c.get("proposed") or {}).get("operations", [])
                    ],
                    "fields": m_dict.get("fields") or [],
                    "missing_keys": self.cloud_store.missing_keys(m_obj) if m_obj else [],
                    "setup": m_dict.get("setup") or [],
                    "last": c.get("last"),
                })
            return {
                "connections": rows,
                "trusts": self.cloud_store.trusts(),
                "auto_connect": mcp_bridges.auto_enabled(self.app_ledger),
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
            conn_id = str(p.get("connection") or p.get("connection_id") or p.get("service") or p.get("id") or "").strip()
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
            conn_id = str(p.get("connection") or p.get("connection_id") or p.get("service") or p.get("id") or "").strip()
            op = str(p.get("operation", "")).strip()
            dept = str(p.get("department", "")).strip()
            if not (conn_id and op and dept and project_id):
                raise EngineError("connection, operation, department, and project_id are required.")
            self.cloud_store.set_trust(conn_id, op, project_id, dept, bool(p.get("on", True)), who)
            return {"ok": True, "trusts": self.cloud_store.trusts()}
        if action in ("approve_connection", "reject_connection"):
            conn_id = str(p.get("connection") or p.get("connection_id") or p.get("service") or p.get("id") or "").strip()
            approve = action == "approve_connection"
            if not conn_id:
                raise EngineError("connection is required.")
            try:
                self.cloud_store.decide(conn_id, approve, str(p.get("reason", "")), who)
            except cloud.CloudError as exc:
                raise EngineError(str(exc)) from exc
            return {"connection": conn_id, "approved": approve}
        if action == "set_key":
            conn_id = str(p.get("connection", "")).strip()
            field = str(p.get("field", "")).strip()
            value = str(p.get("value", ""))
            if not (conn_id and field):
                raise EngineError("connection and field are required.")
            try:
                self.cloud_store.set_key(conn_id, field, value, who)
            except cloud.CloudError as exc:
                raise EngineError(str(exc)) from exc
            m_obj = self.cloud_store.approved(conn_id)
            return {"ok": True, "connection": conn_id, "field": field, "missing_keys": self.cloud_store.missing_keys(m_obj) if m_obj else []}
        if action == "remove":
            conn_id = str(p.get("connection", "")).strip()
            if not conn_id:
                raise EngineError("connection is required.")
            try:
                self.cloud_store.remove(conn_id, who)
            except cloud.CloudError as exc:
                raise EngineError(str(exc)) from exc
            return {"ok": True, "connection": conn_id, "removed": True}
        raise EngineError(f"Unknown connections action: {action!r}")

    # ---- Reception / External Service & Universal MCP Bridges ----

    async def talk_external_service(
        self,
        message: str,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        if not message.strip():
            raise EngineError("message is required.")
        proj_root = self.ledger(project_id).root if project_id else None
        gw_ledger = self.ledger(project_id) if project_id else self.app_ledger
        return await mcp_bridges.run_external_service(
            self.app_ledger,
            self.cloud_store,
            self.gateway(gw_ledger),
            message.strip(),
            project_id=project_id or "",
            project_root=proj_root,
        )

    async def bridges_action(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        who = _actor(actor)
        p = params or {}
        if action == "list":
            return {
                "bridges": mcp_bridges.listing(self.app_ledger),
                "auto_connect": mcp_bridges.auto_enabled(self.app_ledger),
            }
        if action == "set_auto_connect":
            on = bool(p.get("on", True))
            mcp_bridges.set_auto_connect(self.app_ledger, on, who)
            return {"auto_connect": mcp_bridges.auto_enabled(self.app_ledger)}
        if action == "auto_connect":
            bid = str(p.get("bridge_id", "")).strip()
            if not bid:
                raise EngineError("bridge_id is required.")
            try:
                return await mcp_bridges.auto_connect_bridge(
                    self.app_ledger,
                    self.cloud_store,
                    bid,
                    verify_live=bool(p.get("verify_live", True)),
                )
            except (mcp_bridges.BridgeError, cloud.CloudError) as exc:
                raise EngineError(str(exc)) from exc
        if action == "revoke":
            bid = str(p.get("bridge_id", "")).strip()
            if not bid:
                raise EngineError("bridge_id is required.")
            try:
                return mcp_bridges.revoke_bridge(
                    self.app_ledger,
                    self.cloud_store,
                    bid,
                    str(p.get("reason", "Revoked by human override.")),
                    who,
                )
            except (mcp_bridges.BridgeError, cloud.CloudError) as exc:
                raise EngineError(str(exc)) from exc
        if action == "inspect":
            bid = str(p.get("bridge_id", "")).strip()
            entry = mcp_bridges.get_bridge(self.app_ledger, bid)
            if not entry:
                raise EngineError(f"Bridge not found: {bid!r}")
            return entry
        if action == "draft":
            try:
                return mcp_bridges.propose_bridge(
                    self.app_ledger,
                    bridge_id=str(p.get("bridge_id", "")),
                    name=str(p.get("name", "")),
                    app_name=str(p.get("app_name", "")),
                    summary=str(p.get("summary", "")),
                    departments=list(p.get("departments") or []),
                    code=str(p.get("code", "")),
                    dependencies=list(p.get("dependencies") or []),
                    operations=list(p.get("operations") or []),
                    check=str(p.get("check", "")),
                    setup=list(p.get("setup") or []),
                    auth_fields=list(p.get("auth_fields") or []),
                    sources=list(p.get("sources") or []),
                    actor=who,
                )
            except mcp_bridges.BridgeError as exc:
                raise EngineError(str(exc)) from exc
        if action in ("approve", "reject"):
            bid = str(p.get("bridge_id", "")).strip()
            if not bid:
                raise EngineError("bridge_id is required.")
            try:
                return await mcp_bridges.decide_bridge(
                    self.app_ledger,
                    self.cloud_store,
                    bid,
                    approve=(action == "approve"),
                    reason=str(p.get("reason", "")),
                    actor=who,
                    verify_live=bool(p.get("verify_live", True)),
                )
            except (mcp_bridges.BridgeError, cloud.CloudError) as exc:
                raise EngineError(str(exc)) from exc
        raise EngineError(f"Unknown bridges action: {action!r}")

    # ---- Workflow Authoring & Human High-Authority Policy ----

    def workflow_action(
        self,
        project_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        from . import workflow as wf

        led = self.ledger(project_id)
        p = params or {}
        # Respect explicit agent/human authority: AI callers default to actor kind="agent" for directive authority
        if actor in ("human", "owner", "person", "gui", "cli"):
            who = Actor.human(actor)
        elif actor in ("ai", "agent", "mcp"):
            who = Actor.agent(actor)
        else:
            who = _actor(actor)
        try:
            if action == "get":
                return {
                    "projectId": project_id,
                    "policy": wf.project_policy(led, self.app_ledger),
                    "directives": wf.directives(led),
                    "activity": wf.recent_activity(led, self.app_ledger, limit=int(p.get("limit", 60))),
                    "agentCalls": wf.agent_calls(led, limit=int(p.get("limit", 60))),
                }
            if action == "set_policy":
                return {"policy": wf.set_project_policy(led, self.app_ledger, p, _actor(actor))}
            if action == "list_directives":
                return {"directives": wf.directives(led, department=p.get("department"), only_enabled=bool(p.get("only_enabled", False)))}
            if action == "save_directive":
                saved = wf.save_directive(
                    led,
                    title=str(p.get("title", "")),
                    instruction=str(p.get("instruction", "")),
                    target=str(p.get("target", "All")),
                    stage=str(p.get("stage", "Any")),
                    priority=int(p.get("priority", 50)),
                    enabled=bool(p.get("enabled", True)),
                    locked=bool(p.get("locked", False)),
                    directive_id=p.get("id") or p.get("directive_id"),
                    actor=who,
                )
                return {"directive": saved, "directives": wf.directives(led)}
            if action == "remove_directive":
                did = str(p.get("id") or p.get("directive_id") or "").strip()
                res = wf.remove_directive(led, did, who)
                return {**res, "directives": wf.directives(led)}
            if action == "activity":
                return {"activity": wf.recent_activity(led, self.app_ledger, limit=int(p.get("limit", 80)))}
        except wf.WorkflowError as exc:
            raise EngineError(str(exc)) from exc
        raise EngineError(f"Unknown workflow action: {action!r}")

    def _gate_profile(self, led: Ledger) -> str:
        from . import workflow as wf

        return wf.gate_profile(led)

    def _builder_mode(self, led: Ledger) -> str:
        from . import workflow as wf

        return wf.builder_mode(led)

    # ---- External-AI Co-Builder In-the-Loop ----

    def cobuilder_action(
        self,
        project_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        from . import cobuilder

        led = self.ledger(project_id)
        p = params or {}
        if actor in ("human", "owner", "person", "gui", "cli"):
            who = Actor.human(actor)
        else:
            who = Actor.agent(str(actor or "external_ai"))
        try:
            if action == "context":
                return cobuilder.context(led, self.app_ledger, self.cloud_store, department=p.get("department"))
            if action == "summary":
                return cobuilder.summary(led, limit=int(p.get("limit", 30)))
            if action in ("log", "deliverable"):
                kind = "deliverable" if action == "deliverable" else str(p.get("kind", "step"))
                return cobuilder.log_work(
                    led,
                    kind=kind,
                    title=str(p.get("title", "")),
                    summary_text=str(p.get("summary", "")),
                    files=list(p.get("files") or []),
                    department=str(p.get("department", "Software")),
                    status=str(p.get("status", "ok")),
                    metrics=dict(p.get("metrics") or {}),
                    actor=who,
                    commit=bool(p.get("commit", False)),
                )
            if action == "plan":
                return cobuilder.file_plan(led, requirements=list(p.get("requirements") or []), tests=list(p.get("tests") or []), tasks=list(p.get("tasks") or []), actor=who)
            if action == "verify":
                cmd = p.get("command")
                if isinstance(cmd, str):
                    import shlex
                    cmd = shlex.split(cmd)
                return cobuilder.run_verify(
                    led,
                    command=list(cmd or []),
                    cwd_rel=str(p.get("cwd_rel", "")),
                    title=str(p.get("title", "Deterministic Verification")),
                    department=str(p.get("department", "Software")),
                    timeout_s=int(p.get("timeout_s", 120)),
                    files=list(p.get("files") or []),
                    test_key=str(p.get("test_key") or ""),
                    conditions=str(p.get("conditions") or ""),
                    limits=str(p.get("limits") or ""),
                    mistakes=list(p.get("mistakes") or ([p["mistake"]] if p.get("mistake") else [])),
                    fails_with=str(p.get("fails_with") or ""),
                    actor=who,
                )
        except cobuilder.CobuilderError as exc:
            raise EngineError(str(exc)) from exc
        raise EngineError(f"Unknown cobuilder action: {action!r}")

    # ---- Parallel Interactive Mentor ----

    async def mentor_action(
        self,
        project_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        from . import mentor

        led = self.ledger(project_id)
        p = params or {}
        who = Actor.human(actor or "human") if actor in (None, "human", "owner", "person", "gui", "cli") else Actor.agent(str(actor))
        try:
            if action in ("summary", "list"):
                return mentor.summary(led, limit=int(p.get("limit", 30)))
            if action == "config":
                cfg = mentor.set_config(
                    led,
                    enabled=p.get("enabled") if "enabled" in p else None,
                    auto_explain=p.get("auto_explain") if "auto_explain" in p else None,
                    depth=p.get("depth"),
                    max_spend_usd=p.get("max_spend_usd") if "max_spend_usd" in p else None,
                    actor=who,
                )
                return {"config": cfg, "mentor": mentor.summary(led)}
            if action == "explain":
                ev_id = str(p.get("event_id") or "").strip()
                use_llm = bool(p.get("use_llm", True))
                if ev_id:
                    return await mentor.explain_event(
                        led,
                        ev_id,
                        depth=p.get("depth"),
                        force=bool(p.get("force", False)),
                        use_llm=use_llm,
                    )
                return await mentor.explain_recent(
                    led,
                    limit=int(p.get("limit", 5)),
                    depth=p.get("depth"),
                    use_llm=use_llm,
                )
            if action == "record":
                return mentor.record_explanation(
                    led,
                    department=str(p.get("department", "Co-Builder")),
                    headline=str(p.get("headline", "")),
                    what_happened=list(p.get("what_happened") or []),
                    reasoning=str(p.get("reasoning", "")),
                    concepts=list(p.get("concepts") or []),
                    watch_out=str(p.get("watch_out", "")),
                    files=list(p.get("files") or []),
                    trigger_event_id=str(p.get("trigger_event_id", "")),
                    depth=str(p.get("depth", "plain")),
                    actor=who,
                )
            if action == "ask":
                return await mentor.ask_mentor(
                    led,
                    str(p.get("question", "")),
                    note_id=str(p.get("note_id", "")),
                    depth=p.get("depth"),
                    use_llm=bool(p.get("use_llm", True)),
                )
        except mentor.MentorError as exc:
            raise EngineError(str(exc)) from exc
        raise EngineError(f"Unknown mentor action: {action!r}")
