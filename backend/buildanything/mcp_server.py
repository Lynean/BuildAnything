"""FastMCP server exposing BuildAnything as a fully automatable AI engineering tool.

Run via stdio (default for MCP clients like Antigravity, Claude, Cursor, Codex):
    uv run buildanything mcp
Or via streamable HTTP:
    uv run buildanything mcp --http --port 8788
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from fastmcp import FastMCP

from . import autopilot
from .engine import BuildAnythingEngine, DATA_ROOT


def create_mcp(engine: BuildAnythingEngine | None = None) -> FastMCP:
    """Create a FastMCP instance bound to a BuildAnythingEngine."""
    eng = engine or BuildAnythingEngine(DATA_ROOT)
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
    def list_projects(include_disconnected: bool = False) -> list[dict[str, Any]]:
        """List all BuildAnything projects with their current gate, approved gates, and AI spend."""
        return eng.list_projects(include_disconnected=include_disconnected)

    @mcp.tool
    def create_project(
        name: str,
        aim: str = "",
        scope: str = "",
        limit_usd: float | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Create a new engineering project and return its initial status snapshot."""
        return eng.create_project(name=name, aim=aim, scope=scope, limit_usd=limit_usd, actor=actor)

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

    @mcp.tool
    async def advance_project(
        project_id: str,
        max_steps: int = 24,
        immediate: bool = True,
    ) -> dict[str, Any]:
        """Run Headquarters and parallel department agents synchronously until the next decision or idle (skips the 60s office-hours wait by default)."""
        return await eng.advance_project(project_id, max_steps=max_steps, immediate=immediate)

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
            actor=actor,
        )
        return await autopilot.run_project(eng, project_id, policy)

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
        created = eng.create_project(name=name, aim=aim, scope=scope, limit_usd=limit_usd, actor=actor)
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
            actor=actor,
        )
        return await autopilot.run_project(eng, created["id"], policy)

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
        return eng.approve_concept(project_id, team=team, gate_plan=gates, actor=actor)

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
            actor=actor,
        )

    @mcp.tool
    def reject_records(project_id: str, ids: list[str], actor: str = "ai") -> dict[str, Any]:
        """Batch-reject proposed records by ID."""
        return eng.reject_records(project_id, ids=ids, actor=actor)

    @mcp.tool
    def retire_records(
        project_id: str,
        ids: list[str],
        reason: str,
        change_id: str = "",
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Retire/supersede obsolete confirmed or proposed records (e.g., components or parts removed by an approved Change Request) while keeping them in the audit log."""
        return eng.retire_records(project_id, ids=ids, reason=reason, change_id=change_id, actor=actor)

    @mcp.tool
    def decide_findings(
        project_id: str,
        decisions: list[dict[str, Any]],
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Batch-decide Independent Verifier findings. Each item: {id, decision: 'fix'|'fixed'|'accept'|'later'|'dismiss', reason}."""
        return eng.decide_findings(project_id, decisions=decisions, actor=actor)

    @mcp.tool
    def answer_questions(
        project_id: str,
        answers: list[dict[str, Any]],
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Batch-answer open department questions ({request_id, answer}) or clarify vague requirements ({requirement_key, answer})."""
        return eng.answer_questions(project_id, answers=answers, actor=actor)

    @mcp.tool
    def approve_gate(project_id: str, gate: str | None = None, actor: str = "ai") -> dict[str, Any]:
        """Approve the current (or specified) stage gate once all blockers are resolved."""
        return eng.approve_gate(project_id, gate=gate, actor=actor)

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
            actor=actor,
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
            actor=actor,
        )

    @mcp.tool
    def mechanical_tool(
        project_id: str,
        action: Literal["summary", "add_part", "revise_part", "waive_cad", "close_check", "check_clearance", "create_release"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect or update Mechanical parts, revisions, CAD waivers, clearance checks, and fabrication releases."""
        return eng.mechanical_action(project_id, action=action, params=params, actor=actor)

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
        return await eng.electrical_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    async def software_tool(
        project_id: str,
        action: Literal["summary", "build", "run_tests", "set_autotest", "run_bench", "simulation_runs", "list_packets", "upsert_packet"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect Software/Simulation devices, wire packets, and simulation runs; build/check code; run tests (with optional test_filter) or bench; and toggle autotest."""
        return await eng.software_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    def procurement_tool(
        project_id: str,
        action: Literal["summary", "set_budget", "add_order", "mark_arrived"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect BOM prices/orders, set cost or mass budget, log orders, or mark deliveries arrived."""
        return eng.procurement_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    def changes_tool(
        project_id: str,
        action: Literal["list", "propose", "approve", "reject", "reopen"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """List, propose, approve, reject, or reopen Change Requests."""
        return eng.changes_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    def tests_tool(
        project_id: str,
        action: Literal["summary", "approve_all", "accept_proposal", "dismiss_proposal", "record_result", "clarify"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect requirements traceability and tests, approve tests, accept/dismiss proposed results, record physical test results, or clarify vague requirements."""
        return eng.tests_action(project_id, action=action, params=params, actor=actor)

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
        return eng.control_project(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    async def connections_tool(
        action: Literal["list", "requests", "call", "approve_write", "reject_write", "set_trust", "approve_connection", "reject_connection", "set_key", "remove"],
        project_id: str | None = None,
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Manage external API/MCP connections (such as Fusion MCP, Altium, Blender, Figma): list connections (with auth_fields & missing_keys), configure keys, approve/reject/remove connections, inspect or approve/reject queued write requests, call operations, or grant per-project trust."""
        return await eng.connections_action(project_id=project_id, action=action, params=params, actor=actor)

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
        return await eng.bridges_action(action=action, params=params, actor=actor)

    @mcp.tool
    def workflow_tool(
        project_id: str,
        action: Literal["get", "set_policy", "list_directives", "save_directive", "remove_directive", "activity"],
        params: dict[str, Any] | None = None,
        actor: str = "ai",
    ) -> dict[str, Any]:
        """Inspect or author project workflow directives, gate profile (rapid/advisory/strict), builder mode (hybrid/external_ai/internal_agents), autonomy policy, and live activity feed. Human directives carry highest authority and cannot be overwritten by agents."""
        return eng.workflow_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool
    def cobuilder_tool(
        project_id: str,
        action: Literal["context", "summary", "log", "deliverable", "verify"],
        params: dict[str, Any] | None = None,
        actor: str = "external_ai",
    ) -> dict[str, Any]:
        """First-class External-AI Co-Builder loop inside BuildAnything: read active locked human directives & pause state (context), log work steps or register deliverables into the ledger & Mission Control GUI (log / deliverable), run deterministic workspace verification checks (verify), or inspect co-builder history (summary)."""
        return eng.cobuilder_action(project_id, action=action, params=params, actor=actor)

    @mcp.tool(name="buildanything_mentor")
    async def mentor_tool(
        project_id: str,
        action: Literal["summary", "config", "explain", "record", "ask"],
        params: dict[str, Any] | None = None,
        actor: str = "external_ai",
    ) -> dict[str, Any]:
        """Parallel read-only Mentor agent: explain what a department built and why (explain / record), answer interactive follow-up questions (ask), inspect Mentor notes (summary), or configure depth/auto-explain (config)."""
        return await eng.mentor_action(project_id, action=action, params=params, actor=actor)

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
    eng = BuildAnythingEngine(root or DATA_ROOT)
    mcp = create_mcp(eng)
    if transport == "streamable-http":
        mcp.run(transport="streamable-http", host=host, port=port, show_banner=False)
    else:
        mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    run_mcp()
