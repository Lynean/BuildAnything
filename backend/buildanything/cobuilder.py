"""External-AI Co-Builder In-the-Loop protocol for BuildAnything.

Allows an external frontier AI (Antigravity, Claude Code, Codex, etc.) to build code,
visuals, and deliverables directly in the project workspace at 5-10x speed and $0 inner-LLM
cost while staying 100% inside BuildAnything's event-sourced Engineering OS:

- Obeys Human High Authority automatically: respects the project's `hq.paused` kill-switch,
  `builder_mode` policy, and locked Human Workflow Directives.
- Logs every step, registered deliverable, and deterministic verification result into the
  project's append-only ledger (`events.jsonl`), streaming live to Mission Control GUI via SSE.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from . import cloud, files as proj_files, gates, headquarters as hq, shape, workflow, workspace
from .ledger import Actor, Ledger, LedgerError

VALID_WORK_KINDS = ("started", "step", "deliverable", "test_result", "completed", "note")


class CobuilderError(LedgerError):
    pass


def _enforce_authority(ledger: Ledger, kind: str, actor: Actor) -> None:
    """Enforce human kill-switch and builder_mode policy for external Co-Builder actions."""
    if actor.kind == "human" or kind == "note":
        return
    if hq.paused(ledger.events()):
        raise CobuilderError("Project is paused by human kill-switch. Resume the project before continuing Co-Builder work.")
    bmode = workflow.builder_mode(ledger)
    if bmode == "internal_agents":
        raise CobuilderError("Project builder_mode is set to 'internal_agents' by human policy; external Co-Builder work is blocked.")


def _normalize_files(root: Path, paths: list[str] | None) -> list[str]:
    base = root.resolve()
    out: list[str] = []
    for raw in paths or []:
        text = str(raw).strip()
        if not text:
            continue
        p = Path(text)
        try:
            resolved = p.resolve() if p.is_absolute() else (base / text).resolve()
            rel = resolved.relative_to(base).as_posix()
            out.append(rel)
        except Exception:
            out.append(text.replace("\\", "/")[:200])
    return list(dict.fromkeys(out))[:40]


def summary(ledger: Ledger, limit: int = 30) -> dict[str, Any]:
    """Fold all `cobuilder.*` events into live deliverables, test results, and recent steps."""
    recent: list[dict[str, Any]] = []
    deliverables: dict[str, dict[str, Any]] = {}
    tests: list[dict[str, Any]] = []
    total = 0

    for ev in ledger.events():
        kind = ev["kind"]
        if not kind.startswith("cobuilder."):
            continue
        total += 1
        sub = kind.split(".", 1)[1]
        d = ev["data"]
        item = {
            "id": ev["id"],
            "at": ev["at"],
            "kind": sub,
            "title": str(d.get("title", "")),
            "summary": str(d.get("summary", "")),
            "department": str(d.get("department", "Software")),
            "status": str(d.get("status", "ok")),
            "files": list(d.get("files") or []),
            "metrics": dict(d.get("metrics") or {}),
            "by": ev["actor"].get("name", "external_ai"),
        }
        recent.append(item)
        if sub == "deliverable":
            key = item["title"] or (item["files"][0] if item["files"] else ev["id"])
            deliverables[key] = item
        elif sub == "test_result":
            tests.append(item)

    return {
        "totalEvents": total,
        "deliverables": list(deliverables.values())[-20:][::-1],
        "testResults": tests[-15:][::-1],
        "recent": recent[-limit:][::-1],
    }


def context(
    ledger: Ledger,
    app_ledger: Ledger,
    cloud_store: cloud.Store,
    department: str | None = None,
) -> dict[str, Any]:
    """Single-call briefing for an external AI Co-Builder before working on a project."""
    state = ledger.state()
    events = ledger.events()
    pol = workflow.project_policy(ledger, app_ledger)
    all_enabled = workflow.directives(ledger, only_enabled=True)
    wanted_targets = {"all", "co-builder"}
    if department:
        wanted_targets.add(department.strip().lower())
    cur_gate = gates.current_gate(state)
    dirs = [
        d for d in all_enabled
        if d["target"].strip().lower() in wanted_targets and d["stage"] in ("Any", cur_gate)
    ]
    formatted_dirs = ""
    if dirs:
        lines = ["Active workflow directives (Human directives have highest authority):"]
        for d in dirs:
            tag = "HUMAN" if d["authority"] == "human" else "AI"
            lock = " [LOCKED]" if d["locked"] else ""
            lines.append(f"- [{tag}{lock}] ({d['target']} / {d['stage']}) {d['title']}: {d['instruction']}")
        formatted_dirs = "\n".join(lines)

    proj_meta = getattr(state, "project", None) or getattr(state, "meta", None) or {}
    project_trusts = {
        (t["connection"], t["operation"])
        for t in cloud_store.trusts()
        if t.get("project") == ledger.root.name
    }
    connected_tools = []
    for c in cloud_store.listing():
        if c.get("state") != "connected":
            continue
        m_dict = c.get("approved") or c.get("proposed") or {}
        ops = []
        for o in m_dict.get("operations", []):
            ops.append({
                "name": o["name"],
                "writes": bool(o.get("writes")),
                "trusted": (c["id"], o["name"]) in project_trusts,
            })
        connected_tools.append({
            "id": c["id"],
            "name": m_dict.get("name", c["id"]),
            "departments": list(m_dict.get("departments", [])),
            "operations": ops,
        })
    from . import mentor

    return {
        "projectId": ledger.root.name,
        "name": proj_meta.get("name", ""),
        "aim": proj_meta.get("aim", ""),
        "scope": proj_meta.get("scope", ""),
        "rootPath": str(ledger.root.resolve()),
        "team": shape.team(state),
        "currentGate": cur_gate,
        "currentStage": gates.stage(cur_gate, state) if cur_gate else "Complete",
        "paused": hq.paused(events),
        "canBuild": (not hq.paused(events)) and pol.get("builder_mode") != "internal_agents",
        "policy": pol,
        "directives": dirs,
        "directivesText": formatted_dirs,
        "cobuilder": summary(ledger, limit=15),
        "mentorConfig": mentor.config(ledger),
        "connectedTools": connected_tools,
        "nextAction": hq.next_action(ledger),
    }


def log_work(
    ledger: Ledger,
    *,
    kind: str,
    title: str,
    summary_text: str = "",
    files: list[str] | None = None,
    department: str = "Software",
    status: str = "ok",
    metrics: dict[str, Any] | None = None,
    actor: Actor | None = None,
    commit: bool = False,
) -> dict[str, Any]:
    """Record an external AI Co-Builder step, deliverable, or completion in the project ledger."""
    sub = kind.strip().lower()
    if sub not in VALID_WORK_KINDS:
        raise CobuilderError(f"kind must be one of: {', '.join(VALID_WORK_KINDS)}.")
    clean_title = title.strip()[:140]
    if not clean_title:
        raise CobuilderError("title is required.")
    who = actor or Actor.agent("external_ai")
    _enforce_authority(ledger, sub, who)

    norm_files = _normalize_files(ledger.root, files)
    clean_metrics = {str(k)[:60]: v for k, v in (metrics or {}).items() if isinstance(v, (int, float, str, bool))}
    ev = ledger.append(
        who,
        f"cobuilder.{sub}",
        title=clean_title,
        summary=summary_text.strip()[:1200],
        files=norm_files,
        department=department.strip()[:40] or "Software",
        status=status.strip()[:30] or "ok",
        metrics=clean_metrics,
    )
    commit_sha = None
    if commit:
        commit_sha = workspace.commit(ledger.root, f"Co-Builder: {clean_title[:64]}")
    if sub in ("deliverable", "completed"):
        from . import mentor
        mentor.schedule_for_event(ledger, ev["id"])
    return {
        "ok": True,
        "eventId": ev["id"],
        "kind": sub,
        "title": clean_title,
        "files": norm_files,
        "commit": commit_sha,
    }


def run_verify(
    ledger: Ledger,
    *,
    command: list[str],
    cwd_rel: str = "",
    title: str = "Deterministic Verification",
    department: str = "Software",
    timeout_s: int = 120,
    actor: Actor | None = None,
) -> dict[str, Any]:
    """Run a deterministic check inside the project workspace and record structured pass/fail to the ledger."""
    who = actor or Actor.agent("external_ai")
    _enforce_authority(ledger, "test_result", who)
    if not command or not all(isinstance(c, str) and c.strip() for c in command):
        raise CobuilderError("command must be a non-empty list of strings.")
    try:
        workdir = proj_files.inside(ledger.root, cwd_rel) if cwd_rel.strip() else ledger.root.resolve()
    except proj_files.FilesError as exc:
        raise CobuilderError(str(exc)) from exc
    if not workdir.is_dir():
        raise CobuilderError("cwd_rel must point to a folder inside the project.")

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            command,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=max(5, min(600, int(timeout_s))),
        )
        ok = proc.returncode == 0
        out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        ok = False
        out = f"Timed out after {timeout_s}s: {exc}"
        exit_code = -1
    except OSError as exc:
        raise CobuilderError(f"Failed to start verification command: {exc}") from exc

    elapsed = round(time.perf_counter() - t0, 2)
    tail = out[-1000:] if len(out) > 1000 else out
    ev = ledger.append(
        who,
        "cobuilder.test_result",
        title=title.strip()[:140] or "Verification",
        summary=f"{'PASS' if ok else 'FAIL'} (exit {exit_code}, {elapsed}s): {tail[:400]}",
        files=[],
        department=department.strip()[:40] or "Software",
        status="pass" if ok else "fail",
        metrics={"exit_code": exit_code, "seconds": elapsed, "ok": ok},
    )
    from . import mentor
    mentor.schedule_for_event(ledger, ev["id"])
    return {
        "ok": ok,
        "exitCode": exit_code,
        "seconds": elapsed,
        "outputTail": tail,
        "eventId": ev["id"],
    }
