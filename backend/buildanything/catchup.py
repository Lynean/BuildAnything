"""Catch-up: what changed in the project since a department last reported, built by code from the ledger.
Each round starts from this and the live checks rather than from the department's own earlier messages, which can say
"waiting on X" long after X arrived (Mechanical sent 20 such replies on 2026-12-07). Code lists facts only: answers,
other departments' reports, check results that flipped, decisions and files written. Non-goal: summarising or judging them.
"""
from __future__ import annotations

from typing import Any

MAX_LINES = 30


def _since(events: list[dict[str, Any]], department: str) -> int | None:
    """Index just after the department's last report, or None if it has never reported."""
    for i in range(len(events) - 1, -1, -1):
        e = events[i]
        if e["kind"] == "report.filed" and e["data"].get("department") == department:
            return i + 1
    return None


def changes(events: list[dict[str, Any]], department: str) -> dict[str, Any]:
    start = _since(events, department)
    if start is None:
        return {"since": "This is your first report, so everything in the briefing is new."}
    before, after = events[:start], events[start:]
    raised = {e["data"]["id"]: e["data"] for e in events if e["kind"] == "request.raised"}
    changes_by_id = {e["data"]["id"]: e["data"] for e in events if e["kind"] == "change.proposed"}
    checks_before = {e["data"]["stage"]: e["data"] for e in before if e["kind"] == "ci.result"}  # by check, not by version of the code it ran on
    checks_now: dict[str, dict[str, Any]] = {}
    lines: list[str] = []
    written: dict[tuple[str, str], set[str]] = {}
    decided: dict[str, int] = {}
    for e in after:
        k, d = e["kind"], e["data"]
        if k in ("request.answered", "request.person_answered", "request.failed"):
            asked = raised.get(d.get("id"), {})
            if department in (asked.get("sender"), asked.get("to")):
                who = asked.get("to") if asked.get("sender") == department else asked.get("sender")
                verb = "failed" if k == "request.failed" else "was answered"
                text = d.get("answer") or d.get("message") or ""
                lines.append(f"The request {'you sent to' if asked.get('sender') == department else 'from'} {who} ({str(asked.get('question', ''))[:120]}) {verb}: {str(text)[:300]}")
        elif k == "request.routed" and raised.get(d.get("id"), {}).get("sender") == department and d.get("action") in ("decline", "reword", "assign"):
            lines.append(f"Your request ({str(raised[d['id']].get('question', ''))[:120]}) was declined: {str(d.get('reason', ''))[:200]}")
        elif k == "report.filed" and d.get("department") != department:
            lines.append(f"{d.get('department')} reported {d.get('type')}: {str(d.get('for_person', ''))[:240]}")
        elif k == "command.person" and d.get("department") == department:
            lines.append(f"The person sent you {d.get('type')}: {str(d.get('reason', ''))[:240]}")
        elif k in ("change.approved", "change.rejected", "change.auto_approved"):
            c = changes_by_id.get(d.get("id"), {})
            lines.append(f"Change {c.get('number', '?')} ({str(c.get('title', ''))[:100]}) was {k.split('.')[1].replace('_', ' ')}: {str(d.get('reason', ''))[:160]}")
        elif k == "ci.result":
            checks_now[d["stage"]] = d
        elif k == "firmware.generated":
            written.setdefault((d.get("device", "?"), d.get("scope") or "code"), set()).update(d.get("files") or [])
        elif k in ("record.confirmed", "record.rejected", "record.superseded"):
            decided[k.split(".")[1]] = decided.get(k.split(".")[1], 0) + 1
    for stage, now in checks_now.items():
        was = checks_before.get(stage)
        if was is None or bool(was.get("ok")) != bool(now.get("ok")):
            state = "passes" if now.get("ok") else "fails: " + "; ".join(now.get("problems") or [])[:200]
            lines.append(f"{stage.replace(':', ' ')} {'now ' if was is not None else ''}{state}")
    for (device, scope), files in written.items():
        lines.append(f"New {scope} code for {device}: {len(files)} files, such as {', '.join(sorted(files)[:3])}")
    if decided:
        lines.append("Records " + ", ".join(f"{kind}: {n}" for kind, n in sorted(decided.items())))
    dropped = len(lines) - MAX_LINES
    out = lines[-MAX_LINES:] if dropped > 0 else lines
    return {"since": f"Since your last report ({len(after)} project events). Start from these and the live checks, not your earlier messages: anything you said you were waiting for may have arrived.",
            "changes": (["(older changes left out: " + str(dropped) + ")"] if dropped > 0 else []) + (out or ["Nothing that concerns you has changed."])}
