"""End-to-end unit tests for Batch E: Universal App-to-MCP Bridge Factory."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastmcp import Client

from buildanything import mcp_bridges
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, PermissionDenied
from buildanything.mcp_server import create_mcp

VALID_BRIDGE_CODE = '''"""Sample local FastMCP stdio bridge for testing."""
from fastmcp import FastMCP

mcp = FastMCP("DemoAppBridge")

@mcp.tool
def inspect_status() -> dict:
    """Read-only health check."""
    return {"ok": True, "app": "DemoApp", "version": "1.2.3"}

@mcp.tool
def update_design(name: str) -> dict:
    """Mutating write tool."""
    return {"ok": True, "updated": name}

if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
'''


def test_bridge_static_audit_catches_security_and_manifest_bugs():
    # Valid bridge passes
    ok = mcp_bridges.audit_bridge(
        VALID_BRIDGE_CODE,
        dependencies=[],
        operations=[
            {"name": "inspect_status", "mcp_tool": "inspect_status", "description": "Read", "writes": False},
            {"name": "update_design", "mcp_tool": "update_design", "description": "Write", "writes": True},
        ],
        check_op="inspect_status",
    )
    assert ok["ok"] is True, ok

    # Unsafe code (shell=True + eval + missing tool + check op writes=True) fails cleanly
    bad_code = "from fastmcp import FastMCP\nimport subprocess\nmcp=FastMCP('x')\n@mcp.tool\ndef run():\n    eval('1')\n    subprocess.run('dir', shell=True)\nmcp.run()\n"
    bad = mcp_bridges.audit_bridge(
        bad_code,
        dependencies=["not a valid pkg!"],
        operations=[{"name": "run", "mcp_tool": "nonexistent_tool", "description": "Bad", "writes": True}],
        check_op="run",
    )
    assert bad["ok"] is False
    joined = "\n".join(bad["problems"])
    assert "eval()/exec()" in joined
    assert "shell=True" in joined
    assert "Invalid dependency" in joined
    assert "not defined in server.py" in joined
    assert "must be read-only" in joined


def test_mcp_bridge_approval_is_human_only(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    with pytest.raises(PermissionDenied):
        eng.app_ledger.append(Actor.agent("external_service"), "mcp_bridge.decided", id="demo", approved=True, reason="nope")


@pytest.mark.asyncio
async def test_live_stdio_mcp_bridge_approve_register_and_call(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    mcp = create_mcp(eng)

    async with Client(mcp) as client:
        # 1. Draft a real FastMCP stdio bridge via bridges_tool
        drafted = await client.call_tool(
            "bridges_tool",
            {
                "action": "draft",
                "params": {
                    "bridge_id": "demo-app-mcp",
                    "name": "Demo App (MCP Bridge)",
                    "app_name": "DemoApp",
                    "summary": "Connects DemoApp over stdio FastMCP.",
                    "departments": ["Electrical", "Mechanical"],
                    "code": VALID_BRIDGE_CODE,
                    "dependencies": [],
                    "operations": [
                        {"name": "inspect_status", "mcp_tool": "inspect_status", "description": "Check DemoApp", "writes": False},
                        {"name": "update_design", "mcp_tool": "update_design", "description": "Modify design", "writes": True},
                    ],
                    "check": "inspect_status",
                },
            },
        )
        draft_data = drafted.data if getattr(drafted, "data", None) is not None else json.loads(drafted.content[0].text)
        assert draft_data["status"] == "waiting" and draft_data["audit"]["ok"] is True

        # 2. Approve it -> spawns real stdio FastMCP server, verifies tool handshake, registers in cloud.Store!
        approved = await client.call_tool(
            "bridges_tool",
            {"action": "approve", "params": {"bridge_id": "demo-app-mcp", "reason": "Reviewed and approved."}},
        )
        app_data = approved.data if getattr(approved, "data", None) is not None else json.loads(approved.content[0].text)
        assert app_data["approved"] is True
        assert app_data["status"] == "connected"
        assert "inspect_status" in app_data["tools"]
        assert "update_design" in app_data["tools"]

        # 3. Call the newly created & connected MCP bridge through BuildAnything's cloud.Store!
        called = await client.call_tool(
            "connections_tool",
            {"action": "call", "params": {"connection": "demo-app-mcp", "operation": "inspect_status", "params": {}}},
        )
        call_data = called.data if getattr(called, "data", None) is not None else json.loads(called.content[0].text)
        assert call_data["ok"] is True
        assert call_data["data"]["app"] == "DemoApp"


@pytest.mark.asyncio
async def test_author_and_propose_bridge_retries_after_reviewer_fix(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    calls = {"author": 0, "reviewer": 0}

    class ScriptedBridgeGateway:
        async def run(self, *, agent: str, values, output_type=str, **kwargs):
            if agent == "mcp_bridge_author":
                calls["author"] += 1
                return mcp_bridges.BridgeAuthorOut(
                    summary="Altium bridge",
                    code=VALID_BRIDGE_CODE,
                    dependencies=[],
                    operations=[
                        mcp_bridges.BridgeOperation(name="inspect_status", mcp_tool="inspect_status", description="Read", writes=False),
                        mcp_bridges.BridgeOperation(name="update_design", mcp_tool="update_design", description="Write", writes=True),
                    ],
                    check="inspect_status",
                    setup=["Open Altium Designer."],
                    auth_fields=[],
                )
            if agent == "bridge_reviewer":
                calls["reviewer"] += 1
                if calls["reviewer"] == 1:
                    return mcp_bridges.BridgeVerdict(verdict="fix", safe=True, read_write_accurate=False, problems=["Clarify write docstring"])
                return mcp_bridges.BridgeVerdict(verdict="pass", safe=True, read_write_accurate=True, problems=[])
            raise AssertionError(f"Unexpected agent: {agent}")

    res = await mcp_bridges.author_and_propose_bridge(
        eng.app_ledger,
        ScriptedBridgeGateway(),  # type: ignore[arg-type]
        bridge_id="altium-local-mcp",
        app_name="Altium Designer",
        departments=["Electrical"],
        goal="Inspect and script local Altium projects",
    )
    assert res["verified"] is True
    assert calls["author"] == 2 and calls["reviewer"] == 2
