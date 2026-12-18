"""Lean local state helpers replacing the retired 156KB inner-LLM Headquarters orchestrator."""
from __future__ import annotations
from typing import Any

DEPARTMENTS = ("Electrical", "Mechanical", "Software", "Procurement", "Simulation")
MAX_STEPS = 12


class HeadquartersError(RuntimeError):
    pass


class Services:
    def __init__(self, paper_index: Any = None, registry: Any = None, *_a: Any, **_kw: Any) -> None:
        self.paper_index = paper_index
        self.registry = registry


def concept_approved(ledger: Any) -> bool:
    return any(e.get("kind") == "concept.approved" for e in ledger.events())


def paused(events: list[dict[str, Any]]) -> bool:
    for e in reversed(events):
        if e.get("kind") == "hq.paused":
            return bool(e.get("data", {}).get("paused"))
    return False


def next_action(ledger: Any, running: set[str] | None = None, busy: set[str] | None = None) -> str | None:
    if not concept_approved(ledger):
        return "concept"
    return None


def needs(ledger: Any) -> list[dict[str, Any]]:
    return []


def requests_view(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for event in events:
        d = event.get("data", {})
        if event.get("kind") == "request.raised":
            out[d["id"]] = {"id": d["id"], "from": d.get("sender"), "to": d.get("to"), "question": d.get("question"), "why": d.get("why"), "answer": None, "status": "open", "at": event.get("at")}
        elif event.get("kind") == "request.answered" and d.get("id") in out:
            out[d["id"]].update(answer=d.get("answer"), status="answered", outcome=d.get("outcome"))
        elif event.get("kind") == "request.person_answered" and d.get("id") in out:
            out[d["id"]].update(answer=d.get("answer"), status="answered")
    return list(out.values())


def work_view(ledger: Any) -> dict[str, Any]:
    return {"departments": [], "agents": [], "running": [], "recent": []}


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM autopilot 'headquarters.{name}' is not included in the skill.")
    return _noop
