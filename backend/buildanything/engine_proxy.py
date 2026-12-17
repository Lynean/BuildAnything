"""Lets the MCP server run on Mission Control's code instead of the code it started with.

An MCP client (Claude Code, Antigravity, Codex) keeps its MCP server process for the whole session, so fixes made to the app
didn't reach it until someone reconnected it by hand. This proxy forwards each engine call to Mission Control's
/api/engine/call when Mission Control is running on the same data folder, and Mission Control is restarted whenever the app
changes. When it isn't running, calls go to the local engine as before. Code enforces which methods may be forwarded
(FORWARDED); everything else stays local. Non-goal: the MCP tool list and schemas themselves still update only on reconnect.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

FORWARDED = frozenset({
    "status_snapshot", "list_projects", "get_gate_report", "create_project", "workflow_action", "tests_action",
    "talk_external_service", "talk_department", "talk_concept", "software_action", "set_gate_criterion", "retire_records",
    "reject_records", "read_file", "procurement_action", "mentor_action", "mechanical_action", "list_pending_records",
    "list_files", "electrical_action", "decide_findings", "control_project", "connections_action", "confirm_records",
    "cobuilder_action", "changes_action", "bridges_action", "approve_gate", "approve_concept", "answer_questions",
    "advance_project", "inbox_action",
})
API = os.environ.get("BUILDANYTHING_API", "http://127.0.0.1:8787").rstrip("/")
_CHECK_EVERY = 10.0


class ForwardingEngine:
    """Looks like a BuildAnythingEngine; forwards the public engine calls to Mission Control when it is up."""

    def __init__(self, local: Any, api: str = API) -> None:
        self._local = local
        self._api = api
        self._seen: tuple[float, bool] = (0.0, False)

    def _mission_control(self) -> bool:
        checked, up = self._seen
        if time.time() - checked < _CHECK_EVERY:
            return up
        up = False
        try:
            with urllib.request.urlopen(f"{self._api}/api/engine/ping", timeout=0.7) as resp:
                info = json.loads(resp.read().decode("utf-8"))
            up = Path(info.get("root", "")).resolve() == Path(self._local.root).resolve()
        except (OSError, ValueError, urllib.error.URLError):
            up = False
        self._seen = (time.time(), up)
        return up

    def _post(self, method: str, args: tuple, kwargs: dict) -> Any:
        body = json.dumps({"method": method, "args": list(args), "kwargs": kwargs}, default=str).encode("utf-8")
        req = urllib.request.Request(f"{self._api}/api/engine/call", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=3600) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        if not out.get("ok"):
            from .engine import EngineError

            raise EngineError(out.get("error") or "Mission Control refused the call.")
        return out.get("result")

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._local, name)
        if name not in FORWARDED or not callable(target):
            return target
        if inspect.iscoroutinefunction(target):
            async def forward_async(*args: Any, **kwargs: Any) -> Any:
                if self._mission_control():
                    return await asyncio.to_thread(self._post, name, args, kwargs)
                return await target(*args, **kwargs)
            return forward_async

        def forward(*args: Any, **kwargs: Any) -> Any:
            if self._mission_control():
                return self._post(name, args, kwargs)
            return target(*args, **kwargs)
        return forward
