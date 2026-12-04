"""Event-sourced Workflow Authoring & Human High-Authority Policy for BuildAnything.

Lets humans (via GUI/API) AND AI agents (via MCP/CLI/API) inspect and author workflow directives,
stage targets, and autonomy policies without adding any external database — everything lives inside
the project's append-only hash-chained ledger.

Authority model:
- AI-first by default: verified MCP bridges auto-connect, autopilot can advance stages, and agents
  can read and propose/add workflow directives.
- Human has high authority (never mandatory for routine steps, always able to override):
  * Human directives carry authority='human' and cannot be overwritten or deleted by an agent.
  * Human can pause/resume HQ instantly, toggle auto-connect policy, edit/lock directives, or
    override any gate/connector/finding.
"""
from __future__ import annotations

import uuid
from typing import Any

from . import gates, headquarters as hq, mcp_bridges, skills as skillbook
from .ledger import Actor, Ledger, LedgerError
from .shape import DEPARTMENT_TYPES

VALID_TARGETS = ("All", *DEPARTMENT_TYPES, "External Service", "Internal Service", "Co-Builder")
VALID_GATE_PROFILES = ("rapid", "advisory", "strict")
VALID_BUILDER_MODES = ("hybrid", "external_ai", "internal_agents")
DEFAULT_WORKFLOW_POLICY: dict[str, Any] = {
    "mode": "ai_first",  # "ai_first" | "supervised" | "manual"
    "gate_profile": "strict",  # "rapid" | "advisory" | "strict"
    "builder_mode": "hybrid",  # "hybrid" | "external_ai" | "internal_agents"
    "auto_confirm_verified": True,
    "auto_decide_findings": "fix_high_med",
    "max_spend_usd": 20.0,
    "stop_before_gate": "G5",
}


class WorkflowError(LedgerError):
    pass


def directives(ledger: Ledger, *, department: str | None = None, only_enabled: bool = False) -> list[dict[str, Any]]:
    """Active workflow directives folded from the project ledger, ordered by priority then creation."""
    items: dict[str, dict[str, Any]] = {}
    for ev in ledger.events():
        kind = ev["kind"]
        d = ev["data"]
        if kind == "workflow.directive_saved":
            did = str(d["id"])
            items[did] = {
                "id": did,
                "title": str(d.get("title", "")),
                "instruction": str(d.get("instruction", "")),
                "target": str(d.get("target", "All")),
                "stage": str(d.get("stage", "Any")),
                "priority": int(d.get("priority", 50)),
                "enabled": bool(d.get("enabled", True)),
                "locked": bool(d.get("locked", False)),
                "authority": ev["actor"]["kind"],
                "by": ev["actor"]["name"],
                "updatedAt": ev["at"],
            }
        elif kind == "workflow.directive_removed":
            items.pop(str(d.get("id", "")), None)

    out = list(items.values())
    if only_enabled:
        out = [x for x in out if x["enabled"]]
    if department:
        want = department.strip().lower()
        out = [x for x in out if x["target"] == "All" or x["target"].lower() == want]
    # Human directives sort ahead of agent directives at equal priority
    out.sort(key=lambda x: (0 if x["authority"] == "human" else 1, x["priority"], x["updatedAt"]))
    return out


def save_directive(
    ledger: Ledger,
    *,
    title: str,
    instruction: str,
    target: str = "All",
    stage: str = "Any",
    priority: int = 50,
    enabled: bool = True,
    locked: bool = False,
    directive_id: str | None = None,
    actor: Actor,
) -> dict[str, Any]:
    """Create or update a workflow directive. Human directives / locked directives cannot be overwritten by agents."""
    clean_title = title.strip()[:120]
    clean_inst = instruction.strip()[:1200]
    if not clean_title or not clean_inst:
        raise WorkflowError("Directive requires both a title and an instruction.")
    clean_target = next((t for t in VALID_TARGETS if t.lower() == target.strip().lower()), "")
    if not clean_target:
        raise WorkflowError(f"target must be one of: {', '.join(VALID_TARGETS)}.")
    clean_stage = stage.strip().upper() if stage.strip().upper() in ("G0", "G1", "G2", "G3", "G4", "G5", "G6") else "Any"
    did = (directive_id or f"dir_{uuid.uuid4().hex[:10]}").strip()

    existing = next((x for x in directives(ledger) if x["id"] == did), None)
    if existing and actor.kind != "human" and (existing["authority"] == "human" or existing["locked"]):
        raise WorkflowError(f"Directive {did!r} was authored or locked by a human and cannot be modified by an agent.")

    is_locked = bool(locked) if actor.kind == "human" else False
    ledger.append(
        actor,
        "workflow.directive_saved",
        id=did,
        title=clean_title,
        instruction=clean_inst,
        target=clean_target,
        stage=clean_stage,
        priority=max(1, min(100, int(priority))),
        enabled=bool(enabled),
        locked=is_locked,
    )
    return next(x for x in directives(ledger) if x["id"] == did)


def remove_directive(ledger: Ledger, directive_id: str, actor: Actor) -> dict[str, Any]:
    """Remove a workflow directive. Agents cannot remove human-authored or locked directives."""
    existing = next((x for x in directives(ledger) if x["id"] == directive_id), None)
    if not existing:
        raise WorkflowError(f"Unknown workflow directive: {directive_id!r}.")
    if actor.kind != "human" and (existing["authority"] == "human" or existing["locked"]):
        raise WorkflowError(f"Directive {directive_id!r} was authored or locked by a human and cannot be removed by an agent.")
    ledger.append(actor, "workflow.directive_removed", id=directive_id)
    return {"id": directive_id, "removed": True}


def directives_for_department(ledger: Ledger, department: str) -> str:
    """Format active directives for injection into a department Lead's prompt context."""
    state = ledger.state()
    cur_gate = gates.current_gate(state)
    items = [
        d for d in directives(ledger, department=department, only_enabled=True)
        if d["stage"] in ("Any", cur_gate)
    ]
    if not items:
        return ""
    lines = ["Active workflow directives (Human directives have highest authority):"]
    for d in items:
        tag = "HUMAN" if d["authority"] == "human" else "AI"
        lock = " [LOCKED]" if d["locked"] else ""
        lines.append(f"- [{tag}{lock}] ({d['target']} / {d['stage']}) {d['title']}: {d['instruction']}")
    return "\n".join(lines)


def gate_profile(ledger: Ledger) -> str:
    """Project gate enforcement profile: 'rapid' (zero-gate direct), 'advisory' (non-blocking), or 'strict' (full G0-G6)."""
    prof = DEFAULT_WORKFLOW_POLICY["gate_profile"]
    for ev in ledger.events():
        if ev["kind"] == "workflow.policy_set" and ev["actor"]["kind"] == "human":
            val = ev["data"].get("gate_profile")
            if val in VALID_GATE_PROFILES:
                prof = val
    return prof


def builder_mode(ledger: Ledger) -> str:
    """Who builds code/deliverables: 'hybrid' (external AI + internal agents), 'external_ai', or 'internal_agents'."""
    mode = DEFAULT_WORKFLOW_POLICY["builder_mode"]
    for ev in ledger.events():
        if ev["kind"] == "workflow.policy_set" and ev["actor"]["kind"] == "human":
            val = ev["data"].get("builder_mode")
            if val in VALID_BUILDER_MODES:
                mode = val
    return mode


def project_policy(ledger: Ledger, app_ledger: Ledger) -> dict[str, Any]:
    """Combined autonomy & authority policy for the project and app-level connectors."""
    pol = dict(DEFAULT_WORKFLOW_POLICY)
    for ev in ledger.events():
        if ev["kind"] == "workflow.policy_set" and ev["actor"]["kind"] == "human":
            for k in DEFAULT_WORKFLOW_POLICY:
                if k in ev["data"] and ev["data"][k] is not None:
                    pol[k] = ev["data"][k]
    return {
        **pol,
        "paused": hq.paused(ledger.events()),
        "auto_connect_bridges": mcp_bridges.auto_enabled(app_ledger),
        "auto_approve_skills": skillbook.auto_enabled(app_ledger),
    }


def set_project_policy(ledger: Ledger, app_ledger: Ledger, patch: dict[str, Any], actor: Actor) -> dict[str, Any]:
    """Human high-authority policy update spanning project autopilot defaults, gate profile, pause, and auto-connect."""
    if "paused" in patch and patch["paused"] is not None:
        ledger.append(actor, "hq.paused", paused=bool(patch["paused"]))
    if "auto_connect_bridges" in patch and patch["auto_connect_bridges"] is not None:
        mcp_bridges.set_auto_connect(app_ledger, bool(patch["auto_connect_bridges"]), actor)
    if "auto_approve_skills" in patch and patch["auto_approve_skills"] is not None:
        app_ledger.append(actor, "skills.auto_set", on=bool(patch["auto_approve_skills"]))

    proj_fields: dict[str, Any] = {}
    if "mode" in patch and patch["mode"] in ("ai_first", "supervised", "manual"):
        proj_fields["mode"] = patch["mode"]
    if "gate_profile" in patch and patch["gate_profile"] is not None:
        gp = str(patch["gate_profile"]).strip().lower()
        if gp not in VALID_GATE_PROFILES:
            raise WorkflowError(f"gate_profile must be one of: {', '.join(VALID_GATE_PROFILES)}.")
        proj_fields["gate_profile"] = gp
    if "builder_mode" in patch and patch["builder_mode"] is not None:
        bm = str(patch["builder_mode"]).strip().lower()
        if bm not in VALID_BUILDER_MODES:
            raise WorkflowError(f"builder_mode must be one of: {', '.join(VALID_BUILDER_MODES)}.")
        proj_fields["builder_mode"] = bm
    if "auto_confirm_verified" in patch and patch["auto_confirm_verified"] is not None:
        proj_fields["auto_confirm_verified"] = bool(patch["auto_confirm_verified"])
    if "auto_decide_findings" in patch and patch["auto_decide_findings"] in ("fix_high_med", "fix_all", "accept_all", "stop"):
        proj_fields["auto_decide_findings"] = patch["auto_decide_findings"]
    if "max_spend_usd" in patch and patch["max_spend_usd"] is not None:
        val = float(patch["max_spend_usd"])
        if val <= 0:
            raise WorkflowError("max_spend_usd must be above zero.")
        proj_fields["max_spend_usd"] = val
    if "stop_before_gate" in patch and patch["stop_before_gate"] in ("G0", "G1", "G2", "G3", "G4", "G5", "G6", ""):
        proj_fields["stop_before_gate"] = patch["stop_before_gate"]

    if proj_fields:
        ledger.append(actor, "workflow.policy_set", **proj_fields)
    return project_policy(ledger, app_ledger)


def recent_activity(ledger: Ledger, app_ledger: Ledger, limit: int = 80) -> list[dict[str, Any]]:
    """Merged live activity feed from the active project ledger and app-level connector/bridge ledger."""
    rows: list[dict[str, Any]] = []
    for scope, led in (("project", ledger), ("app", app_ledger)):
        for ev in led.events()[-limit:]:
            rows.append({
                "id": ev["id"],
                "at": ev["at"],
                "scope": scope,
                "kind": ev["kind"],
                "actor": ev["actor"],
                "summary": _summarize_event(ev),
                "data": _compact_data(ev["data"]),
            })
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows[:limit]


def _compact_data(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in data.items():
        if k in ("code", "content", "snapshot", "raw"):
            continue
        if isinstance(v, str) and len(v) > 280:
            out[k] = v[:280] + "…"
        elif isinstance(v, list) and len(v) > 12:
            out[k] = v[:12]
        else:
            out[k] = v
    return out


def _summarize_event(ev: dict[str, Any]) -> str:
    kind = ev["kind"]
    d = ev["data"]
    who = f"{ev['actor'].get('kind')}:{ev['actor'].get('name')}"
    if kind == "spend.recorded":
        return f"{d.get('area', '?')} · {d.get('agent', '?')} ({d.get('tier', '')}) · ${float(d.get('usd', 0)):.4f}"
    if kind == "report.filed":
        return f"{d.get('department', '?')} filed {d.get('type', '?')} report: {str(d.get('for_person', ''))[:140]}"
    if kind == "dept.message":
        return f"{d.get('department', '?')} ({d.get('role', '?')}): {str(d.get('text', ''))[:140]}"
    if kind == "gate.approved":
        return f"Gate {d.get('gate', '?')} approved by {who}"
    if kind == "mcp_bridge.proposed":
        return f"Proposed MCP bridge {d.get('id')} for {d.get('app_name', '?')}"
    if kind == "mcp_bridge.reviewed":
        return f"Security review for {d.get('id')}: verdict={d.get('verdict')} safe={d.get('safe')}"
    if kind == "mcp_bridge.decided":
        verb = "connected" if d.get("approved") else "rejected/revoked"
        return f"MCP bridge {d.get('id')} {verb} by {who}"
    if kind == "conn.decided":
        verb = "connected" if d.get("approved") else "rejected"
        return f"Connector {d.get('id')} {verb} by {who}"
    if kind == "conn.called":
        return f"Called {d.get('id')}.{d.get('operation')} -> ok={d.get('ok')} ({d.get('seconds', 0)}s)"
    if kind == "workflow.directive_saved":
        return f"Directive saved ({d.get('target')}): {d.get('title')}"
    if kind == "workflow.policy_set":
        parts = [f"{k}={v}" for k, v in d.items() if k in ("mode", "gate_profile", "builder_mode", "max_spend_usd", "stop_before_gate")]
        return f"Workflow policy updated ({', '.join(parts) or 'settings'}) by {who}"
    if kind.startswith("cobuilder."):
        sub = kind.split(".", 1)[1]
        status = f" [{d.get('status')}]" if d.get("status") else ""
        dept = f"{d.get('department')} · " if d.get("department") else ""
        return f"[Co-Builder:{sub}]{status} {dept}{d.get('title', '')} — {str(d.get('summary', ''))[:120]}"
    if kind == "bridges.auto_set":
        return f"Auto-connect MCP bridges set to {'ON' if d.get('on') else 'OFF'}"
    if kind == "hq.paused":
        return f"Project HQ {'PAUSED' if d.get('paused') else 'RESUMED'} by {who}"
    if kind == "record.proposed":
        return f"Proposed {d.get('type')} {d.get('id')}"
    if kind == "record.confirmed":
        return f"Confirmed {d.get('id')}"
    return f"{kind} ({who})"
