"""FastMCP server exposing BuildAnything as a fully automatable AI engineering tool.

Run via stdio (default for MCP clients like Antigravity, Claude, Cursor, Codex):
    uv run buildanything mcp
Or via streamable HTTP:
    uv run buildanything mcp --http --port 8788
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

from fastmcp import FastMCP

from . import autopilot
from .engine import BuildAnythingEngine, DATA_ROOT, EngineError

PERSON_NAMES = {"human", "owner", "person", "user", "gui", "cli"}
STAYS_PAUSED = "The person paused this project, so only they can resume it, in Mission Control or their own terminal. Ask them."


def _caller(name: str | None) -> str:
    """Whoever calls through MCP is an AI client, whatever name it gives, so it can't write with the person's authority."""
    text = (name or "").strip()
    return "ai" if not text or text.lower() in PERSON_NAMES else text


_STATUS_KEEP = ("currentGate", "currentStage", "paused", "nextAction", "spentUsd", "limitUsd", "pendingCounts", "running")


def slim_status(status: Any) -> Any:
    """Action results carried the whole project status (about 4 KB) on every call, which fills a coding agent's context.
    They now carry a summary; get_project_status still returns everything."""
    if not isinstance(status, dict) or "blockers" not in status:
        return status
    blockers = status.get("blockers") or []
    return {**{k: status.get(k) for k in _STATUS_KEEP if k in status}, "blockerCount": len(blockers), "blockers": blockers[:3],
            "openQuestionCount": len(status.get("openQuestions") or []), "more": "Call get_project_status for the full status."}


class _SlimResults:
    """Wraps the engine so any result's embedded 'status' is summarised. status_snapshot itself is left whole."""

    def __init__(self, eng: Any) -> None:
        self._eng = eng

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._eng, name)
        if not callable(target) or name == "status_snapshot":
            return target

        def trim(result: Any) -> Any:
            if isinstance(result, dict) and isinstance(result.get("status"), dict):
                return {**result, "status": slim_status(result["status"])}
            return result

        def call(*args: Any, **kwargs: Any) -> Any:
            if isinstance(kwargs.get("params"), dict):
                from .engine import agent_params

                kwargs["params"] = agent_params(kwargs["params"])
            out = target(*args, **kwargs)
            if asyncio.iscoroutine(out):
                async def later() -> Any:
                    return trim(await out)
                return later()
            return trim(out)
        return call


def create_mcp(engine: BuildAnythingEngine | None = None) -> FastMCP:
    """Create a FastMCP instance bound to a BuildAnythingEngine."""
    raw = engine or BuildAnythingEngine(DATA_ROOT)
    eng = _SlimResults(raw)
    mcp = FastMCP(
        name="BuildAnything",
        instructions=(
            "BuildAnything is a multi-agent hardware and software engineering platform "
            "(Headquarters + Mechanical, Electrical, Software, Simulation, Procurement departments) "
            "backed by an append-only Ledger and deterministic automatic checks. "
            "Use create_and_run_project or run_autopilot for hands-off end-to-end execution up to G4 (Check), "
            "or use get_project_status, advance_project, confirm_records, talk_department, and approve_gate "
            "for step-by-step supervision."
        ),
    )

    # ---- Project lifecycle & orchestration ----

    @mcp.tool
    def list_projects(include_disconnected: bool = False) -> dict[str, Any]:
        """List all BuildAnything projects with their current gate, approved gates, and AI spend."""
        items = eng.list_projects(include_disconnected=include_disconnected)
        return {"projects": items, "count": len(items)}

    @mcp.tool
    def create_project(
        name: str,
        aim: str = "",
        scope: str = "",
        limit_usd: float | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Create a new engineering project and return its initial status snapshot."""
        return eng.create_project(name=name, aim=aim, scope=scope, limit_usd=limit_usd, actor=_caller(actor))

    @mcp.tool
    def get_project_status(project_id: str) -> dict[str, Any]:
        """Get a compact all-in-one status snapshot: gates, spend, telemetry, team, needs, blockers, pending counts, deliverables, and next action."""
        return eng.status_snapshot(project_id)

    @mcp.tool
    def list_pending_records(
        project_id: str,
        record_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """List individual proposed records with IDs, summaries, verified flags, and fields so you can selectively confirm or reject them."""
        return eng.list_pending_records(project_id, record_types=record_types)

    _advance_tasks: dict[str, asyncio.Task[dict[str, Any]]] = {}

    @mcp.tool
    async def advance_project(
        project_id: str,
        max_steps: int = 24,
        immediate: bool = True,
        timeout_s: float = 120.0,
        background: bool = False,
        max_usd: float | None = None,
    ) -> dict[str, Any]:
        """Run Headquarters and parallel department agents until the next decision or idle.

        Only one driver runs a project: if Mission Control is already driving it, this waits for that run and
        reports it (drove=false, driver=...) instead of starting a second one. max_usd caps this round's AI spend:
        once reached, running jobs finish and nothing new starts.

        If execution exceeds timeout_s (default 120s, safely under MCP 3-minute limits) or
        background=True is passed, the run continues cleanly in the background instead of
        aborting; call get_project_status or advance_project again to collect the result.
        """
        task = _advance_tasks.get(project_id)
        if task is None or task.done():
            task = asyncio.create_task(
                eng.advance_project(project_id, max_steps=max_steps, immediate=immediate, max_usd=max_usd)
            )
            _advance_tasks[project_id] = task
            task.add_done_callback(
                lambda t, pid=project_id: _advance_tasks.pop(pid, None)
                if _advance_tasks.get(pid) is t
                else None
            )
            started_new = True
        else:
            started_new = False

        if background:
            return {
                "status": "started" if started_new else "running",
                "projectId": project_id,
                "snapshot": eng.status_snapshot(project_id),
            }

        wait_cap = max(0.05, float(timeout_s)) if timeout_s is not None else None
        done, _ = await asyncio.wait({task}, timeout=wait_cap)
        if task in done:
            return task.result()
        return {
            "status": "running",
            "timedOutWait": True,
            "waitedSeconds": wait_cap,
            "projectId": project_id,
            "message": "Advance is still running in the background. Call get_project_status or advance_project again to wait for completion.",
            "snapshot": eng.status_snapshot(project_id),
        }

    @mcp.tool
    async def run_autopilot(
        project_id: str,
        target_gate: str = "G4",
        max_spend_usd: float | None = None,
        max_rounds: int = 12,
        concept_answers: str | None = None,
        team: list[str] | None = None,
        auto_approve_concept: bool = True,
        auto_confirm_verified: bool = True,
        auto_confirm_unverified: bool = False,
        auto_autotest: bool = True,
        auto_decide_findings: Literal["fix_high_med", "fix_all", "accept_all", "stop"] = "fix_high_med",
        auto_accept_disputed_warnings: bool = True,
        auto_approve_changes: Literal["recommended", "all", "stop"] = "recommended",
        auto_accept_criteria_proposals: bool = True,
        auto_accept_test_proposals: bool = True,
        auto_approve_gates: bool = True,
        cost_budget_usd: float | None = None,
        cost_currency: str = "USD",
        mass_budget_g: float | None = None,
        auto_close_asks: bool = False,
        actor: str = "autopilot",
    ) -> dict[str, Any]:
        """Fully automated policy-driven loop driving a project to target_gate (default G4 / Check).

        Preserves all automatic checks, Ledger provenance, and spend limits. Never fakes physical
        measurements or bypasses failing gate blockers; returns status='needs_input' if caller
        input or manual resolution is required.
        """
        policy = autopilot.AutopilotPolicy(
            target_gate=target_gate,
            max_spend_usd=max_spend_usd,
            max_rounds=max_rounds,
            concept_answers=concept_answers,
            team=team,
            auto_approve_concept=auto_approve_concept,
            auto_confirm_verified=auto_confirm_verified,
            auto_confirm_unverified=auto_confirm_unverified,
            auto_autotest=auto_autotest,
            auto_decide_findings=auto_decide_findings,
            auto_accept_disputed_warnings=auto_accept_disputed_warnings,
            auto_approve_changes=auto_approve_changes,
            auto_accept_criteria_proposals=auto_accept_criteria_proposals,
            auto_accept_test_proposals=auto_accept_test_proposals,
            auto_approve_gates=auto_approve_gates,
            cost_budget_usd=cost_budget_usd,
            cost_currency=cost_currency,
            mass_budget_g=mass_budget_g,
            auto_close_asks=auto_close_asks,
            actor=_caller(actor),
        )
        return await autopilot.run_project(raw, project_id, policy)

    @mcp.tool
    async def create_and_run_project(
        name: str,
        aim: str,
        scope: str = "",
        target_gate: str = "G4",
        limit_usd: float = 20.0,
        max_rounds: int = 12,
        concept_answers: str | None = None,
        team: list[str] | None = None,
        cost_budget_usd: float | None = None,
        cost_currency: str = "USD",
        mass_budget_g: float | None = None,
        auto_confirm_unverified: bool = False,
        actor: str = "autopilot",
    ) -> dict[str, Any]:
        """One-shot tool: create a new project and immediately run Autopilot up to target_gate (default G4 / Check)."""
        created = eng.create_project(name=name, aim=aim, scope=scope, limit_usd=limit_usd, actor=_caller(actor))
        policy = autopilot.AutopilotPolicy(
            target_gate=target_gate,
            max_spend_usd=limit_usd,
            max_rounds=max_rounds,
            concept_answers=concept_answers,
            team=team,
            cost_budget_usd=cost_budget_usd,
            cost_currency=cost_currency,
            mass_budget_g=mass_budget_g,
            auto_confirm_unverified=auto_confirm_unverified,
            actor=_caller(actor),
        )
        return await autopilot.run_project(raw, created["id"], policy)

    # ---- Concept, batch approvals, findings, questions, gates ----

    @mcp.tool
    async def talk_concept(project_id: str, message: str) -> dict[str, Any]:
        """Send a message or design constraints to Headquarters' Concept Partner and get the updated draft."""
        return await eng.talk_concept(project_id, message)

    @mcp.tool
    def approve_concept(
        project_id: str,
        team: list[str] | None = None,
        gates: list[dict[str, Any]] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Approve the current concept draft (optionally overriding team departments or gate plan) and pass G0."""
        return eng.approve_concept(project_id, team=team, gate_plan=gates, actor=_caller(actor))

    @mcp.tool
    def confirm_records(
        project_id: str,
        ids: list[str] | None = None,
        record_types: list[str] | None = None,
        only_verified: bool = True,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Batch-confirm proposed records by explicit IDs or by record_types (claim, requirement, task, interface, part_proposal, component, parameter, net, test, device_fact)."""
        return eng.confirm_records(
            project_id,
            ids=ids,
            record_types=record_types,
            only_verified=only_verified,
            actor=_caller(actor),
        )

    @mcp.tool
    def reject_records(project_id: str, ids: list[str], actor: str = "ai") -> dict[str, Any]:
        """Batch-reject proposed records by ID."""
        return eng.reject_records(project_id, ids=ids, actor=_caller(actor))

    @mcp.tool
    def retire_records(
        project_id: str,
        ids: list[str],
        reason: str,
        change_id: str = "",
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Retire/supersede obsolete confirmed or proposed records (e.g., components or parts removed by an approved Change Request) while keeping them in the audit log."""
        return eng.retire_records(project_id, ids=ids, reason=reason, change_id=change_id, actor=_caller(actor))

    @mcp.tool
    def decide_findings(
        project_id: str,
        decisions: list[dict[str, Any]],
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Batch-decide Independent Verifier findings. Each item: {id, decision: 'fix'|'fixed'|'accept'|'later'|'dismiss', reason}."""
        return eng.decide_findings(project_id, decisions=decisions, actor=_caller(actor))

    @mcp.tool
    def answer_questions(
        project_id: str,
        answers: list[dict[str, Any]],
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Batch-answer open department questions ({request_id, answer}) or clarify vague requirements ({requirement_key, answer})."""
        return eng.answer_questions(project_id, answers=answers, actor=_caller(actor))

    @mcp.tool
    async def approve_gate(project_id: str, gate: str | None = None, actor: str = "ai") -> dict[str, Any]:
        """Approve the current (or specified) stage gate once all blockers are resolved."""
        return eng.approve_gate(project_id, gate=gate, actor=_caller(actor))

    @mcp.tool
    def get_gate_report(project_id: str, gate: str | None = None) -> dict[str, Any]:
        """Read the Markdown gate report and current blockers for a stage gate."""
        return eng.get_gate_report(project_id, gate=gate)

    @mcp.tool
    def set_gate_criterion(
        project_id: str,
        gate: str,
        index: int,
        met: bool = True,
        note: str = "",
        accept_proposal: bool = False,
        reject_reason: str = "",
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Tick/untick a stage criterion, or accept/reject Headquarters' criterion check proposal."""
        return eng.set_gate_criterion(
            project_id,
            gate=gate,
            index=index,
            met=met,
            note=note,
            accept_proposal=accept_proposal,
            reject_reason=reject_reason,
            actor=_caller(actor),
        )

    # ---- Department & engineering tools ----

    @mcp.tool
    async def talk_department(
        project_id: str,
        department: Literal["Mechanical", "Electrical", "Software", "Simulation", "Procurement"],
        message: str,
        command_type: Literal["RECHECK", "TASK"] | None = None,
        max_turns: int | None = None,
        tier: Literal["Fast", "Standard", "Deep"] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Chat directly with a department Lead (with optional max_turns 4..24 and tier override), or queue a RECHECK/TASK command."""
        return await eng.talk_department(
            project_id,
            department=department,
            message=message,
            command_type=command_type,
            max_turns=max_turns,
            tier=tier,
            actor=_caller(actor),
        )

    @mcp.tool
    def mechanical_tool(
        project_id: str,
        action: Literal["summary", "add_part", "revise_part", "waive_cad", "link_cad", "close_check", "check_clearance", "create_release"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect or update Mechanical parts, revisions, CAD waivers, clearance checks, and fabrication releases."""
        return eng.mechanical_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def electrical_tool(
        project_id: str,
        action: Literal[
            "summary",
            "add_component",
            "extract_limits",
            "extract_facts",
            "draft_nets",
            "upsert_net",
            "merge_nets",
            "accept_warning",
            "waive_need",
            "mark_doc_missing",
            "mark_no_datasheet",
            "set_variant",
            "mark_owned",
            "ack_packet",
            "attach_datasheet_url",
            "attach_datasheet_file",
            "retire_component",
            "list_packets",
            "upsert_packet",
        ],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect or update Electrical components, datasheets (including URL/file attachment), limits, facts, circuit nets (upsert_net/merge_nets with refdes), wire packets (raw/checksum), and compatibility warnings."""
        return await eng.electrical_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def software_tool(
        project_id: str,
        action: Literal["summary", "build", "run_tests", "set_autotest", "run_bench", "simulation_runs", "list_packets", "upsert_packet"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect Software/Simulation devices, wire packets, and simulation runs; build/check code; run tests (with optional test_filter) or bench; and toggle autotest."""
        return await eng.software_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    def procurement_tool(
        project_id: str,
        action: Literal["summary", "set_budget", "add_order", "mark_arrived"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect BOM prices/orders, set cost or mass budget, log orders, or mark deliveries arrived."""
        return eng.procurement_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    def changes_tool(
        project_id: str,
        action: Literal["list", "propose", "review", "approve", "reject", "reopen"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """List, propose, approve, reject, or reopen Change Requests."""
        return eng.changes_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    def tests_tool(
        project_id: str,
        action: Literal["summary", "approve_all", "accept_proposal", "dismiss_proposal", "record_result", "clarify", "propose_result", "blocked", "set_proof", "to_review", "review", "rewrite_test", "keep_test"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect requirements traceability and tests, approve tests, accept/dismiss proposed results, record physical test results, or clarify vague requirements.
        propose_result: {"test_key", "value" or "outcome", "evidence", "evidence_events": [ledger event ids of tool output]}: records itself under
        advisory/rapid when the cited tool output shows the result, otherwise waits for the person.
        blocked: {"test_key", "reason"} when a test couldn't run. set_proof: {"key", "proof_needed"} states or raises the proof a requirement needs.
        review: {"test_key", "by", "model", "same_vendor", "verdict": no_issue|issues, "notes"} records what someone other than the author found."""
        return eng.tests_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def inbox_tool(
        project_id: str,
        action: Literal["list", "decide"] = "list",
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Everything waiting for a person in one list: proposed records, undecided findings, open questions, connection
        writes, department tool requests and message acknowledgements. Each item has an id, a kind and its allowed decisions.
        list: params {"kinds": [...]} optional. decide: params {"decisions": [{"id": ..., "decision": approve|reject|fix|accept|later|dismiss|answer|close,
        "answer" or "reason": ...}]}. Returns per-item results and what is left."""
        return await eng.inbox_action(project_id, action=action, params=params, actor=_caller(actor))

    # ---- Files & control ----

    @mcp.tool
    def list_project_files(project_id: str, path: str = "") -> dict[str, Any]:
        """List files and folders inside a project workspace (read-only)."""
        return eng.list_files(project_id, path=path)

    @mcp.tool
    def read_project_file(project_id: str, path: str, start: int = 0, max_chars: int = 24000) -> dict[str, Any]:
        """Read a text file (deliverable, code, report, CAD script) inside a project workspace, or return metadata for binary files."""
        return eng.read_file(project_id, path=path, start=start, max_chars=max_chars)

    @mcp.tool
    def control_project(
        project_id: str,
        action: Literal["pause", "resume", "retry", "set_limit", "waive_research", "save", "handoff", "close_asks", "set_scope", "set_shape", "add_department", "remove_department", "disconnect", "provider_status"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Control project execution: pause/resume, retry failed step, change spend limit, waive research, commit/handoff, close tool asks, set scope/shape, add/remove departments, disconnect, or check AI provider key status."""
        if action == "resume":
            raise EngineError(STAYS_PAUSED)
        return eng.control_project(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def connections_tool(
        action: Literal["list", "requests", "call", "approve_write", "reject_write", "set_trust", "approve_connection", "reject_connection", "set_key", "remove"],
        project_id: str | None = None,
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Manage external API/MCP connections (such as Fusion MCP, Altium, Blender, Figma): list connections (with auth_fields & missing_keys), configure keys, approve/reject/remove connections, inspect or approve/reject queued write requests, call operations, or grant per-project trust."""
        return await eng.connections_action(project_id=project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def external_service_tool(
        message: str,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Ask Reception's External Service to connect ANY external desktop or cloud app (Altium Designer, Blender, Figma, KiCad, SolidWorks, etc.) via an existing MCP/API, maintained stdio MCP, or a newly authored, security-reviewed & auto-connected local FastMCP bridge."""
        return await eng.talk_external_service(message=message, project_id=project_id)

    @mcp.tool
    async def bridges_tool(
        action: Literal["list", "inspect", "draft", "auto_connect", "set_auto_connect", "approve", "reject", "revoke"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect, draft, auto-connect (when policy allows & checks pass), toggle auto-connect policy, approve, reject, or revoke custom local FastMCP app bridges."""
        return await eng.bridges_action(action=action, params=params, actor=_caller(actor))

    @mcp.tool
    def workflow_tool(
        project_id: str,
        action: Literal["get", "set_policy", "list_directives", "save_directive", "remove_directive", "activity"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect or author project workflow directives, gate profile (rapid/advisory/strict), builder mode (hybrid/external_ai/internal_agents), autonomy policy, and live activity feed. Human directives carry highest authority and cannot be overwritten by agents."""
        if action == "set_policy" and (params or {}).get("paused") is not None and not (params or {})["paused"]:
            raise EngineError(STAYS_PAUSED)
        return eng.workflow_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool
    async def cobuilder_tool(
        project_id: str,
        action: Literal["context", "summary", "plan", "log", "deliverable", "verify"],
        params: dict[str, Any] | None = None,
        actor: str = "external_ai",
    ) -> dict[str, Any]:
        """First-class External-AI Co-Builder loop inside BuildAnything: read active locked human directives & pause state (context), file requirements and the tests that prove them with no model call (plan), log work steps or register deliverables into the ledger & Mission Control GUI (log / deliverable), run deterministic workspace verification checks (verify), or inspect co-builder history (summary)."""
        return eng.cobuilder_action(project_id, action=action, params=params, actor=_caller(actor))

    @mcp.tool(name="buildanything_mentor")
    async def mentor_tool(
        project_id: str,
        action: Literal["summary", "config", "explain", "record", "ask"],
        params: dict[str, Any] | None = None,
        actor: str = "external_ai",
    ) -> dict[str, Any]:
        """Parallel read-only Mentor agent: explain what a department built and why (explain / record), answer interactive follow-up questions (ask), inspect Mentor notes (summary), or configure depth/auto-explain (config)."""
        return await eng.mentor_action(project_id, action=action, params=params, actor=_caller(actor))

    # ---- MCP Resources ----

    @mcp.resource("buildanything://projects")
    def resource_projects() -> str:
        """All projects in BuildAnything as JSON."""
        return json.dumps(eng.list_projects(), indent=2)

    @mcp.resource("buildanything://project/{project_id}/status")
    def resource_project_status(project_id: str) -> str:
        """Compact JSON status snapshot for one project."""
        return json.dumps(eng.status_snapshot(project_id), indent=2)

    @mcp.resource("buildanything://project/{project_id}/report/{gate}")
    def resource_gate_report(project_id: str, gate: str) -> str:
        """Markdown gate report for one project stage."""
        return eng.get_gate_report(project_id, gate=gate)["report"]

    return mcp


def run_mcp(
    transport: Literal["stdio", "streamable-http"] = "stdio",
    host: str = "127.0.0.1",
    port: int = 8788,
    root: Path | None = None,
) -> None:
    """Start the BuildAnything MCP server."""
    from .engine_proxy import ForwardingEngine

    # Calls go to Mission Control when it runs on the same data folder, so app fixes reach this long-lived process.
    eng = ForwardingEngine(BuildAnythingEngine(root or DATA_ROOT))
    mcp = create_mcp(eng)  # type: ignore[arg-type]
    if transport == "streamable-http":
        mcp.run(transport="streamable-http", host=host, port=port, show_banner=False)
    else:
        mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    run_mcp()
