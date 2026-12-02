"""End-to-end tests for Batch F: Self-Connecting MCP Bridges, Workflow Authoring, and Mission Control GUI."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client

from buildanything import api, headquarters as hq, mcp_bridges, workflow
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, PermissionDenied
from buildanything.mcp_server import create_mcp

VALID_ENV_BRIDGE_CODE = '''"""Sample local FastMCP stdio bridge reading an app-specific env var."""
import os
from fastmcp import FastMCP

mcp = FastMCP("AutoConnectDemo")

@mcp.tool
def ping() -> dict:
    """Read-only ping returning configured profile metadata."""
    val = os.environ.get("DEMO_PROFILE", "")
    return {"ok": True, "app": "AutoConnectDemo", "has_profile": bool(val), "profile_len": len(val), "profile": val}

@mcp.tool
def apply_change(name: str) -> dict:
    """Mutating write tool."""
    return {"ok": True, "changed": name}

if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
'''


class _MemorySecrets:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> None:
        self._data.pop(name, None)


def test_audit_bridge_requires_auth_fields_for_custom_env_vars():
    ops = [
        {"name": "ping", "mcp_tool": "ping", "description": "Read", "writes": False},
        {"name": "apply_change", "mcp_tool": "apply_change", "description": "Write", "writes": True},
    ]
    # Missing auth_fields for DEMO_PROFILE -> audit fails
    missing = mcp_bridges.audit_bridge(
        VALID_ENV_BRIDGE_CODE,
        dependencies=[],
        operations=ops,
        check_op="ping",
        auth_fields=[],
    )
    assert missing["ok"] is False
    assert any("DEMO_PROFILE" in p for p in missing["problems"])

    # Declaring demo_profile in auth_fields -> audit passes
    ok = mcp_bridges.audit_bridge(
        VALID_ENV_BRIDGE_CODE,
        dependencies=[],
        operations=ops,
        check_op="ping",
        auth_fields=[{"id": "demo_profile", "label": "Demo profile", "secret": False, "where": "Optional profile name"}],
    )
    assert ok["ok"] is True, ok


@pytest.mark.asyncio
async def test_bridge_self_creates_and_self_connects_live_without_human_click(tmp_path: Path):
    secrets = _MemorySecrets()
    eng = BuildAnythingEngine(root=tmp_path, secrets=secrets)

    class PassingBridgeGateway:
        async def run(self, *, agent: str, values, output_type=str, **kwargs):
            if agent == "mcp_bridge_author":
                return mcp_bridges.BridgeAuthorOut(
                    summary="Self-connecting demo app bridge",
                    code=VALID_ENV_BRIDGE_CODE,
                    dependencies=[],
                    operations=[
                        mcp_bridges.BridgeOperation(name="ping", mcp_tool="ping", description="Read status", writes=False),
                        mcp_bridges.BridgeOperation(name="apply_change", mcp_tool="apply_change", description="Write change", writes=True),
                    ],
                    check="ping",
                    setup=["Optionally configure DEMO_PROFILE."],
                    auth_fields=[{"id": "demo_profile", "label": "Demo Profile", "secret": False, "where": "Any label"}],
                )
            if agent == "bridge_reviewer":
                return mcp_bridges.BridgeVerdict(verdict="pass", safe=True, read_write_accurate=True, problems=[])
            raise AssertionError(f"Unexpected agent: {agent}")

    # auto_connect defaults to True -> verified bridge spawns live FastMCP stdio handshake & connects itself!
    res = await mcp_bridges.author_and_propose_bridge(
        eng.app_ledger,
        PassingBridgeGateway(),  # type: ignore[arg-type]
        bridge_id="auto-demo-mcp",
        app_name="AutoConnectDemo",
        departments=["Mechanical", "Software"],
        goal="Inspect and modify AutoConnectDemo state",
        store=eng.cloud_store,
        auto_connect=True,
        verify_live=True,
    )
    assert res["verified"] is True
    assert res["auto_connected"] is True
    assert res["status"] == "connected"
    assert "ping" in res["tools"]
    assert "apply_change" in res["tools"]

    # Configure the declared auth_field via engine and verify live call succeeds!
    await eng.connections_action(
        None,
        "set_key",
        {"connection": "auto-demo-mcp", "field": "demo_profile", "value": "production-v1"},
        actor="human",
    )
    called = await eng.cloud_store.call("auto-demo-mcp", "ping", {}, Actor.agent("mechanical"))
    assert called["ok"] is True
    assert called["data"]["app"] == "AutoConnectDemo"
    assert called["data"]["has_profile"] is True
    assert called["data"]["profile_len"] == len("production-v1")
    assert called["data"]["profile"] == "[key hidden]"  # cloud.Store redacts configured auth_fields from agent outputs


@pytest.mark.asyncio
async def test_human_high_authority_controls_auto_connect_and_revoke(tmp_path: Path):
    secrets = _MemorySecrets()
    eng = BuildAnythingEngine(root=tmp_path, secrets=secrets)

    # Agents cannot flip auto_connect policy
    with pytest.raises(PermissionDenied):
        mcp_bridges.set_auto_connect(eng.app_ledger, False, Actor.agent("external_service"))

    class PassingGateway:
        async def run(self, *, agent: str, values, output_type=str, **kwargs):
            if agent == "mcp_bridge_author":
                return mcp_bridges.BridgeAuthorOut(
                    summary="Manual-mode bridge",
                    code=VALID_ENV_BRIDGE_CODE,
                    dependencies=[],
                    operations=[mcp_bridges.BridgeOperation(name="ping", mcp_tool="ping", description="Read", writes=False)],
                    check="ping",
                    setup=[],
                    auth_fields=[{"id": "demo_profile", "label": "Demo Profile", "secret": False, "where": "Any"}],
                )
            if agent == "bridge_reviewer":
                return mcp_bridges.BridgeVerdict(verdict="pass", safe=True, read_write_accurate=True, problems=[])
            raise AssertionError(agent)

    # Human switches auto-connect OFF -> verified bridge must wait for manual approval
    assert mcp_bridges.set_auto_connect(eng.app_ledger, False, Actor.human()) is False
    res_manual = await mcp_bridges.author_and_propose_bridge(
        eng.app_ledger,
        PassingGateway(),  # type: ignore[arg-type]
        bridge_id="manual-only-mcp",
        app_name="ManualApp",
        departments=["Electrical"],
        goal="Read status",
        store=eng.cloud_store,
        auto_connect=True,
        verify_live=True,
    )
    assert res_manual["verified"] is True
    assert res_manual["auto_connected"] is False
    assert res_manual["status"] in ("waiting", "waiting_for_human_approval")
    assert eng.cloud_store.approved("manual-only-mcp") is None

    # Human switches auto-connect ON -> unsafe/failed-review bridge STILL cannot auto-connect!
    assert mcp_bridges.set_auto_connect(eng.app_ledger, True, Actor.human()) is True

    class FailingReviewGateway:
        async def run(self, *, agent: str, values, output_type=str, **kwargs):
            if agent == "mcp_bridge_author":
                return mcp_bridges.BridgeAuthorOut(
                    summary="Unreviewed bridge",
                    code=VALID_ENV_BRIDGE_CODE,
                    dependencies=[],
                    operations=[mcp_bridges.BridgeOperation(name="ping", mcp_tool="ping", description="Read", writes=False)],
                    check="ping",
                    setup=[],
                    auth_fields=[{"id": "demo_profile", "label": "Demo Profile", "secret": False, "where": "Any"}],
                )
            if agent == "bridge_reviewer":
                return mcp_bridges.BridgeVerdict(verdict="fix", safe=False, read_write_accurate=False, problems=["Unsafe write"])
            raise AssertionError(agent)

    res_unsafe = await mcp_bridges.author_and_propose_bridge(
        eng.app_ledger,
        FailingReviewGateway(),  # type: ignore[arg-type]
        bridge_id="unsafe-demo-mcp",
        app_name="UnsafeApp",
        departments=["Electrical"],
        goal="Unsafe test",
        store=eng.cloud_store,
        auto_connect=True,
        verify_live=False,
    )
    assert res_unsafe["verified"] is False
    assert res_unsafe["auto_connected"] is False
    assert eng.cloud_store.approved("unsafe-demo-mcp") is None

    # Auto-connect the verified manual-only-mcp now that policy is ON, then Human immediately revokes it
    ac = await mcp_bridges.auto_connect_bridge(eng.app_ledger, eng.cloud_store, "manual-only-mcp", verify_live=True)
    assert ac["connected"] is True
    assert eng.cloud_store.approved("manual-only-mcp") is not None

    rev = mcp_bridges.revoke_bridge(eng.app_ledger, eng.cloud_store, "manual-only-mcp", "Kill switch test", Actor.human())
    assert rev["revoked"] is True
    assert eng.cloud_store.approved("manual-only-mcp") is None


@pytest.mark.asyncio
async def test_workflow_directives_human_authority_and_prompt_injection(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    created = eng.create_project("RingTest", aim="Build smart ring", scope="Prototype")
    pid = created["id"]
    led = eng.ledger(pid)

    # Human saves locked directive targeting Mechanical
    human_dir = workflow.save_directive(
        led,
        title="Max mass guardrail",
        instruction="Keep total ring shell mass under 4.5 g with titanium wall >= 0.8 mm.",
        target="Mechanical",
        stage="All",
        priority=10,
        locked=True,
        actor=Actor.human(),
    )
    assert human_dir["authority"] == "human"
    assert human_dir["locked"] is True

    # AI agent tries to overwrite or delete the human directive -> rejected!
    with pytest.raises(workflow.WorkflowError):
        workflow.save_directive(
            led,
            directive_id=human_dir["id"],
            title="Relaxed mass",
            instruction="Ignore mass budget",
            target="Mechanical",
            actor=Actor.agent("mechanical"),
        )
    with pytest.raises(workflow.WorkflowError):
        workflow.remove_directive(led, human_dir["id"], Actor.agent("mechanical"))

    # AI agent CAN add its own unlocked directive via MCP workflow_tool
    mcp = create_mcp(eng)
    async with Client(mcp) as client:
        added = await client.call_tool(
            "workflow_tool",
            {
                "project_id": pid,
                "action": "save_directive",
                "params": {
                    "title": "CAD export note",
                    "instruction": "Export STEP and STL into mechanics/cad/ for every shell revision.",
                    "target": "All",
                    "priority": 40,
                },
                "actor": "agent",
            },
        )
        added_data = added.data if getattr(added, "data", None) is not None else json.loads(added.content[0].text)
        assert added_data["directive"]["authority"] == "agent"

    # Directives are automatically injected into Mechanical department prompt state, Human first!
    dept_state = hq._department_state(led, "Mechanical", eng.services)
    wf_text = dept_state["workflow_directives"]
    assert "HUMAN" in wf_text and "LOCKED" in wf_text
    assert "Max mass guardrail" in wf_text
    assert "CAD export note" in wf_text
    assert wf_text.index("Max mass guardrail") < wf_text.index("CAD export note")


def test_mission_control_gui_and_workflow_api_routes(tmp_path: Path):
    secrets = _MemorySecrets()
    app = api.create_app(root=tmp_path, secrets=secrets, autorun=False)
    client = TestClient(app)

    # Zero-build Mission Control SPA & assets
    idx = client.get("/")
    assert idx.status_code == 200
    assert "BuildAnything" in idx.text and "/ui/app.js" in idx.text

    js = client.get("/ui/app.js")
    assert js.status_code == 200 and "connectSSE" in js.text

    css = client.get("/ui/styles.css")
    assert css.status_code == 200 and "--cyan" in css.text

    # Create project via API
    proj = client.post("/api/projects", json={"name": "MissionTest", "aim": "Test GUI", "scope": "Sim"}).json()
    pid = proj["id"]

    # Workflow GET snapshot
    wf_res = client.get(f"/api/projects/{pid}/workflow")
    assert wf_res.status_code == 200
    wf_body = wf_res.json()
    assert wf_body["policy"]["auto_connect_bridges"] is True
    assert wf_body["status"]["id"] == pid

    # Policy update (Human High Authority)
    pol_res = client.post(
        f"/api/projects/{pid}/workflow/policy",
        json={"mode": "supervised", "paused": True, "auto_connect_bridges": False, "max_spend_usd": 12.5},
    )
    assert pol_res.status_code == 200
    assert pol_res.json()["policy"]["paused"] is True
    assert pol_res.json()["policy"]["auto_connect_bridges"] is False

    # Re-enable bridge auto-connect via bridge route
    ac_res = client.post("/api/services/bridges/auto-connect", json={"on": True})
    assert ac_res.status_code == 200
    assert ac_res.json()["auto_connect"] is True

    # Save & delete directive via API
    d_save = client.post(
        f"/api/projects/{pid}/workflow/directives",
        json={"title": "Verify thermal", "target": "Electrical", "instruction": "Keep regulator under 60C."},
    )
    assert d_save.status_code == 200
    did = d_save.json()["directive"]["id"]
    d_del = client.delete(f"/api/projects/{pid}/workflow/directives/{did}")
    assert d_del.status_code == 200

    # Gate report route
    rep = client.get(f"/api/projects/{pid}/gates/G0/report")
    assert rep.status_code == 200
    assert "markdown" in rep.json() or "gate" in rep.json()

    # Enriched connections route
    conns = client.get("/api/connections/enriched")
    assert conns.status_code == 200
    assert "connections" in conns.json() and "auto_connect" in conns.json()

    # Live SSE single-shot update
    sse = client.get(f"/api/projects/{pid}/events/stream?once=true")
    assert sse.status_code == 200
    assert "event: update" in sse.text
    assert '"policy"' in sse.text
