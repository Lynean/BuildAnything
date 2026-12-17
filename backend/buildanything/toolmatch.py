"""Tool matching (owner's design, 2026-12-07): before a department lead starts a task, a cheap planner sees only the task
and a one-line list of the department's tools, and says what the task needs and which tools cover it. Code checks the
names (exact, then close spellings), gives the lead those tools plus a few it always has, and keeps every other tool
reachable through use_other_tool, so nothing is lost. Needs no tool covers are logged as missing capabilities.
Piloted on Electrical only, behind ENABLED; any failure falls back to the full tool list. Non-goal: choosing tools for the
lead mid-task, or deciding whether a missing capability is worth adding (people and Reception do that).
"""
from __future__ import annotations

import asyncio
import difflib
import inspect
import json
import re
from typing import Any

from .schema import BaseModel, Field

from .ledger import Actor, Ledger

ENABLED = True
PILOT = {"Electrical"}
# Reading the project, asking others and handing over are part of every task, so they're never left out.
ALWAYS = {"look_up_project", "list_deliverables", "read_deliverable", "read_department_reports", "request_department",
          "request_tool", "hand_to_person", "ask_department", "check_messages", "save_deliverable"}
SYSTEM = Actor.system("toolmatch")


class Need(BaseModel):
    what: str
    tools: list[str] = Field(default_factory=list)


class Needs(BaseModel):
    needs: list[Need] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


def name_of(tool: Any) -> str:
    return getattr(tool, "__name__", "") or getattr(tool, "name", "") or type(tool).__name__


def _callable(tool: Any) -> bool:
    return inspect.isfunction(tool) or inspect.ismethod(tool) or inspect.iscoroutinefunction(tool)


def index(tools: list[Any]) -> list[dict[str, str]]:
    """Each tool's name and the first sentence of its description: enough to plan with, without the full schemas."""
    out = []
    for tool in tools:
        doc = (inspect.getdoc(tool) if _callable(tool) else "") or ("Search the web." if "WebSearch" in name_of(tool) else "")
        first = re.split(r"(?<=[.!?])\s", doc.strip(), maxsplit=1)[0] if doc else ""
        out.append({"name": name_of(tool), "does": first[:200]})
    return out


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def match(needs: Needs, names: list[str]) -> tuple[set[str], list[str]]:
    """Code, not AI: the tool names the planner gave, matched exactly, then ignoring case and punctuation, then by a close
    spelling. A need whose tools all fail to match, or that names none, is missing."""
    by_norm = {_norm(n): n for n in names}
    chosen: set[str] = set()
    missing = [m.strip() for m in needs.missing if m.strip()]
    for need in needs.needs:
        found = set()
        for wanted in need.tools:
            hit = wanted if wanted in names else by_norm.get(_norm(wanted))
            if not hit:
                close = difflib.get_close_matches(_norm(wanted), list(by_norm), n=1, cutoff=0.85)
                hit = by_norm[close[0]] if close else None
            if hit:
                found.add(hit)
        if found:
            chosen |= found
        elif need.what.strip():
            missing.append(need.what.strip())
    return chosen, missing


def other_tools(rest: list[Any]) -> Any:
    """One tool that runs any of the department's tools the planner didn't pick, so a task that turns out bigger still works."""
    table = {name_of(t): t for t in rest if _callable(t)}
    listing = "; ".join(f"{i['name']}: {i['does']}" for i in index(list(table.values())))[:3000]

    async def use_other_tool(name: str, args_json: str = "{}") -> Any:
        try:
            tool = table.get(name)
            if tool is None:
                return {"error": f"There's no other tool called {name}. They are: {', '.join(sorted(table)) or 'none'}."}
            args = json.loads(args_json or "{}")
            if not isinstance(args, dict):
                return {"error": "args_json must be a JSON object of the tool's arguments."}
            result = tool(**args)
            return await result if inspect.isawaitable(result) else result
        except (ValueError, TypeError) as exc:
            return {"error": f"{name} couldn't run with those arguments: {exc}"}

    use_other_tool.__doc__ = ("Run one of your department's other tools, which this task's plan didn't include: give its name and its arguments "
                              "as a JSON object. Use it when the task needs more than the tools you were given. The other tools: " + (listing or "none"))
    return use_other_tool


async def narrow(ledger: Ledger, gateway: Any, department: str, task: str, tools: list[Any]) -> list[Any]:
    """The tools for this task, or all of them when matching is off, not piloted here, or fails."""
    if not ENABLED or department not in PILOT or not task.strip():
        return tools
    try:
        names = [name_of(t) for t in tools]
        needs: Needs = await gateway.run(agent="tool_matcher", output_type=Needs, tools=[], request_limit=2,
                                         values={"task": task[:4000], "capabilities": index(tools)})
        chosen, missing = match(needs, names)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # the lead still works with every tool, as before
        ledger.append(SYSTEM, "tools.matched", department=department, ok=False, error=str(exc)[:300], offered=len(tools))
        return tools
    keep = [t for t in tools if name_of(t) in chosen or name_of(t) in ALWAYS or not _callable(t)]
    rest = [t for t in tools if t not in keep]
    ledger.append(SYSTEM, "tools.matched", department=department, ok=True, offered=len(tools), given=sorted(name_of(t) for t in keep),
                  needs=[n.model_dump() for n in needs.needs][:20], missing=missing[:10])
    return keep + ([other_tools(rest)] if rest else [])
