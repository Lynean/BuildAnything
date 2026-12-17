"""End-to-end FastMCP server tests using fastmcp.Client in-process."""
from __future__ import annotations

import json

import pytest
from fastmcp import Client

from buildanything.engine import BuildAnythingEngine
from buildanything.mcp_server import create_mcp
from test_autopilot import FakePapers, ScriptedGateway


def _payload(result):
    """Extract parsed JSON payload from a FastMCP CallToolResult."""
    if getattr(result, "data", None) is not None:
        return result.data
    text = result.content[0].text
    return json.loads(text)


@pytest.mark.asyncio
async def test_mcp_server_exposes_tools_resources_and_runs_autopilot(tmp_path):
    gw = ScriptedGateway(raise_finding_once=False)
    eng = BuildAnythingEngine(root=tmp_path, papers=FakePapers())
    eng.gateway = lambda led: gw  # type: ignore[method-assign]
    mcp = create_mcp(eng)

    async with Client(mcp) as client:
        tools = await client.list_tools()
        tool_names = {t.name for t in tools}
        for expected in (
            "list_projects",
            "create_project",
            "get_project_status",
            "advance_project",
            "run_autopilot",
            "create_and_run_project",
            "confirm_records",
            "electrical_tool",
            "mechanical_tool",
            "software_tool",
            "procurement_tool",
            "approve_gate",
            "list_project_files",
            "read_project_file",
        ):
            assert expected in tool_names

        # One-shot create_and_run_project to G2
        ran = _payload(
            await client.call_tool(
                "create_and_run_project",
                {
                    "name": "MCP Arm",
                    "aim": "Point a camera at a target.",
                    "target_gate": "G2",
                    "team": ["Software"],
                    "cost_budget_usd": 150.0,
                },
            )
        )
        assert ran["status"] == "reached_target"
        pid = ran["projectId"]
        assert "G2" in ran["gatesApproved"]

        # Electrical tool: add components, upsert net, merge net, summary
        await client.call_tool("electrical_tool", {"project_id": pid, "action": "add_component", "params": {"part_number": "ESP32-S3", "role": "MCU"}})
        await client.call_tool("electrical_tool", {"project_id": pid, "action": "add_component", "params": {"part_number": "SG90", "role": "Servo"}})
        await client.call_tool(
            "electrical_tool",
            {
                "project_id": pid,
                "action": "upsert_net",
                "params": {
                    "name": "5V_RAIL",
                    "kind": "power",
                    "nominal_v": 5.0,
                    "members": [
                        {"component": "ESP32-S3", "pin": "5V", "role": "power_out"},
                        {"component": "SG90", "pin": "VCC", "role": "power_in"},
                    ],
                },
            },
        )
        ee = _payload(await client.call_tool("electrical_tool", {"project_id": pid, "action": "summary"}))
        assert len(ee["components"]) == 2 and any(n["name"] == "5V_RAIL" for n in ee["nets"])

        # List and read generated report files
        listed = _payload(await client.call_tool("list_project_files", {"project_id": pid, "path": "reports"}))
        assert any(e["name"].endswith(".md") for e in listed["entries"])
        first_report = next(e["path"] for e in listed["entries"] if e["name"].endswith(".md"))
        content = _payload(await client.call_tool("read_project_file", {"project_id": pid, "path": first_report}))
        assert content["kind"] == "text" and len(content["content"]) > 20

        # Connections tool (list + pending write requests)
        conn_list = _payload(await client.call_tool("connections_tool", {"action": "list"}))
        assert "connections" in conn_list and isinstance(conn_list["connections"], list)
        conn_reqs = _payload(await client.call_tool("connections_tool", {"action": "requests", "project_id": pid}))
        assert conn_reqs["requests"] == []

        # MCP Resources
        projects_res = await client.read_resource("buildanything://projects")
        projects_json = json.loads(projects_res[0].text)
        assert any(p["id"] == pid for p in projects_json)

        status_res = await client.read_resource(f"buildanything://project/{pid}/status")
        status_json = json.loads(status_res[0].text)
        assert status_json["id"] == pid and status_json["conceptApproved"] is True

        report_res = await client.read_resource(f"buildanything://project/{pid}/report/G2")
        assert "R1" in report_res[0].text

        # list_projects returns a structured dict even when empty or populated
        listed_projects = _payload(await client.call_tool("list_projects", {}))
        assert listed_projects["count"] >= 1
        assert any(p["id"] == pid for p in listed_projects["projects"])

        # cobuilder_tool(deliverable) runs on the event loop and auto-triggers Mentor
        import asyncio
        from buildanything import mentor

        deliv = _payload(
            await client.call_tool(
                "cobuilder_tool",
                {
                    "project_id": pid,
                    "action": "deliverable",
                    "params": {
                        "department": "Software",
                        "title": "BLE HID Prototype Brief",
                        "summary": "Documented the initial BLE HID ring firmware packet format.",
                        "files": [],
                        "commit": False,
                    },
                },
            )
        )
        assert deliv["ok"] is True
        if mentor._BG_TASKS:
            await asyncio.gather(*list(mentor._BG_TASKS), return_exceptions=True)
        msum = _payload(await client.call_tool("buildanything_mentor", {"project_id": pid, "action": "summary"}))
        assert any(n["triggerEventId"] == deliv["eventId"] for n in msum["notes"])

        # advance_project supports background=True without blocking or raising
        bg = _payload(await client.call_tool("advance_project", {"project_id": pid, "max_steps": 1, "background": True}))
        assert bg["status"] in ("started", "running") and bg["projectId"] == pid
        # Collecting via a normal advance_project call finishes cleanly
        fin = _payload(await client.call_tool("advance_project", {"project_id": pid, "max_steps": 1, "timeout_s": 10.0}))
        assert "stepsExecuted" in fin or fin.get("status") == "running"
