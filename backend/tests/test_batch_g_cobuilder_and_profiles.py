"""End-to-end tests for Batch G: External-AI Co-Builder In-the-Loop & Gate Profiles."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client

from buildanything import api, gates, workflow
from buildanything.engine import BuildAnythingEngine, EngineError
from buildanything.ledger import Actor
from buildanything.mcp_server import create_mcp


class _MemorySecrets:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> None:
        self._data.pop(name, None)


def test_gate_profiles_rapid_advisory_and_strict(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path, secrets=_MemorySecrets())
    created = eng.create_project("StrictBot", aim="Build bot", scope="Hardware")
    pid = created["id"]
    led = eng.ledger(pid)

    assert created["gateProfile"] == "strict"
    assert created["builderMode"] == "hybrid"

    # G0 approves cleanly since aim + scope exist; G1 fails in strict mode (no research claim)
    gates.approve(led, "G0", Actor.human())
    with pytest.raises(gates.GateError):
        gates.approve(led, "G1", Actor.human())

    # Switching to 'rapid' allows non-blocking approval while transparently recording advisory_notes
    eng.workflow_action(pid, "set_policy", {"gate_profile": "rapid", "builder_mode": "external_ai"}, actor="human")
    snap = eng.status_snapshot(pid)
    assert snap["gateProfile"] == "rapid"
    assert snap["builderMode"] == "external_ai"

    gates.approve(led, "G1", Actor.human())
    approved_ev = [e for e in led.events() if e["kind"] == "gate.approved" and e["data"]["gate"] == "G1"][-1]
    assert approved_ev["data"]["gate_profile"] == "rapid"
    assert approved_ev["data"].get("advisory_notes")


def test_cobuilder_lifecycle_directives_and_human_kill_switch(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path, secrets=_MemorySecrets())
    created = eng.create_project(
        "RapidApp",
        aim="Fast interactive app",
        scope="Pure software",
        gate_profile="rapid",
        builder_mode="hybrid",
    )
    pid = created["id"]

    # Human locks a workflow directive targeting Co-Builder
    eng.workflow_action(
        pid,
        "save_directive",
        {
            "title": "60 FPS Canvas budget",
            "instruction": "Never use ctx.filter inside the animation loop.",
            "target": "Co-Builder",
            "locked": True,
        },
        actor="human",
    )

    # Co-Builder fetches briefing context
    ctx = eng.cobuilder_action(pid, "context", {"department": "Software"}, actor="external_ai")
    assert ctx["canBuild"] is True
    assert ctx["policy"]["gate_profile"] == "rapid"
    assert "60 FPS Canvas budget" in ctx["directivesText"]

    # Co-Builder logs work and registers a deliverable
    (tmp_path / pid / "app.py").write_text("print('ok')\n", encoding="utf-8")
    logged = eng.cobuilder_action(
        pid,
        "deliverable",
        {
            "title": "Interactive Canvas App",
            "summary": "Built zero-build Canvas renderer with 60 FPS batching.",
            "files": ["app.py"],
            "department": "Software",
            "metrics": {"fps": 60.1},
        },
        actor="external_ai",
    )
    assert logged["ok"] is True
    assert logged["files"] == ["app.py"]

    # Co-Builder runs a deterministic verification command inside workspace
    verified = eng.cobuilder_action(
        pid,
        "verify",
        {"command": [sys.executable, "app.py"], "title": "Smoke test app.py"},
        actor="external_ai",
    )
    assert verified["ok"] is True
    assert verified["exitCode"] == 0
    assert "ok" in verified["outputTail"]

    # Activity feed displays [Co-Builder:...] summaries
    activity = workflow.recent_activity(eng.ledger(pid), eng.app_ledger, limit=20)
    assert any("[Co-Builder:deliverable]" in a["summary"] for a in activity)
    assert any("[Co-Builder:test_result]" in a["summary"] for a in activity)

    # Human kill-switch (paused=True) immediately blocks external Co-Builder edits!
    eng.workflow_action(pid, "set_policy", {"paused": True}, actor="human")
    with pytest.raises(EngineError, match="paused"):
        eng.cobuilder_action(pid, "log", {"title": "Should block", "kind": "step"}, actor="external_ai")

    # Resuming + setting builder_mode='internal_agents' also blocks external Co-Builder
    eng.workflow_action(pid, "set_policy", {"paused": False, "builder_mode": "internal_agents"}, actor="human")
    with pytest.raises(EngineError, match="internal_agents"):
        eng.cobuilder_action(pid, "log", {"title": "Blocked by mode", "kind": "step"}, actor="external_ai")


@pytest.mark.asyncio
async def test_mcp_cobuilder_tool_and_gui_routes(tmp_path: Path):
    secrets = _MemorySecrets()
    eng = BuildAnythingEngine(root=tmp_path, secrets=secrets)
    created = eng.create_project("McpCoBuild", aim="Test MCP cobuilder", scope="Software", gate_profile="rapid")
    pid = created["id"]

    # Call cobuilder_tool via live in-process FastMCP Client
    mcp = create_mcp(eng)
    async with Client(mcp) as client:
        res = await client.call_tool(
            "cobuilder_tool",
            {
                "project_id": pid,
                "action": "log",
                "params": {"kind": "step", "title": "Profiled renderer", "summary": "Eliminated ctx.filter."},
            },
        )
        data = res.data if getattr(res, "data", None) is not None else json.loads(res.content[0].text)
        assert data["ok"] is True

    # Test FastAPI Co-Builder routes, SSE payload, and Mission Control GUI controls
    app = api.create_app(root=tmp_path, secrets=secrets, autorun=False)
    http = TestClient(app)

    idx = http.get("/")
    assert idx.status_code == 200
    assert "polGateProfile" in idx.text and "polBuilderMode" in idx.text and "cobuilderList" in idx.text

    p2 = http.post(
        "/api/projects",
        json={"name": "ApiRapid", "aim": "Fast software", "scope": "Web", "gate_profile": "rapid", "builder_mode": "external_ai"},
    ).json()
    p2_id = p2["id"]
    ctx_r = http.get(f"/api/projects/{p2_id}/cobuilder/context")
    assert ctx_r.status_code == 200
    assert ctx_r.json()["policy"]["gate_profile"] == "rapid"
    assert ctx_r.json()["policy"]["builder_mode"] == "external_ai"

    log_r = http.post(
        f"/api/projects/{p2_id}/cobuilder/log",
        json={"kind": "deliverable", "title": "Preview PNG", "summary": "Rendered tree showcase"},
    )
    assert log_r.status_code == 200 and log_r.json()["ok"] is True

    wf_r = http.get(f"/api/projects/{p2_id}/workflow")
    assert wf_r.status_code == 200
    assert wf_r.json()["cobuilder"]["totalEvents"] == 1

    sse_r = http.get(f"/api/projects/{p2_id}/events/stream?once=true")
    assert sse_r.status_code == 200
    assert '"cobuilder"' in sse_r.text
