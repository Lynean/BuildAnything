"""Unit tests for Batch C commander parity: MCP actions, CLI subcommands, pending listing, packets, and telemetry."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastmcp import Client

from buildanything import cli
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor
from buildanything.mcp_server import create_mcp


def _payload(result):
    if getattr(result, "data", None) is not None:
        return result.data
    return json.loads(result.content[0].text)


@pytest.mark.asyncio
async def test_mcp_commander_parity_actions_and_telemetry(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    mcp = create_mcp(eng)

    async with Client(mcp) as client:
        created = _payload(await client.call_tool("create_project", {"name": "Parity Ring", "aim": "Test Batch C"}))
        pid = created["id"]
        led = eng.ledger(pid)

        # Telemetry fields exist on status_snapshot
        led.append(
            Actor.system("gateway"),
            "spend.recorded",
            agent="lead_software",
            area="Software",
            tier="Standard",
            model="gpt-6.1-terra",
            usd=0.042,
            requests=3,
            input=10000,
            cached=6000,
            output=500,
        )
        snap = _payload(await client.call_tool("get_project_status", {"project_id": pid}))
        assert snap["telemetry"]["spendByArea"]["Software"] == 0.042
        assert snap["telemetry"]["totalRequests"] == 3
        assert snap["telemetry"]["cacheHitRate"] == 0.6
        assert snap["telemetry"]["lastRun"]["agent"] == "lead_software"

        # control_project: add_department & remove_department
        added = _payload(await client.call_tool("control_project", {"project_id": pid, "action": "add_department", "params": {"department": "Simulation", "reason": "Need MuJoCo physics"}}))
        assert "Simulation" in added["team"]
        removed = _payload(await client.call_tool("control_project", {"project_id": pid, "action": "remove_department", "params": {"department": "Simulation", "reason": "Not needed for this test"}}))
        assert "Simulation" not in removed["team"]

        # list_pending_records returns individual proposed records with verified flag
        led.propose(Actor.agent("electrical"), "component", part_number="LSM6DSOXTR", role="IMU")
        led.propose(Actor.agent("datasheet"), "parameter", kind="op_supply_v", label="VDD", min=1.71, typ=1.8, max=3.6, unit="V", value_on_page=True)
        led.propose(Actor.agent("datasheet"), "parameter", kind="op_supply_v", label="Unverified", min=1.0, typ=None, max=2.0, unit="V", value_on_page=False)
        pending = _payload(await client.call_tool("list_pending_records", {"project_id": pid, "record_types": ["component", "parameter"]}))
        assert pending["count"] == 3
        verified_flags = {r["summary"]: r["verified"] for r in pending["records"]}
        assert any(v is True for k, v in verified_flags.items() if "VDD" in k)
        assert any(v is False for k, v in verified_flags.items() if "Unverified" in k)

        # electrical_tool: upsert_packet (raw=True), list_packets, retire_component
        c_res = _payload(await client.call_tool("electrical_tool", {"project_id": pid, "action": "add_component", "params": {"part_number": "EVQP7A01P", "role": "Switch"}}))
        pkt_res = _payload(
            await client.call_tool(
                "electrical_tool",
                {
                    "project_id": pid,
                    "action": "upsert_packet",
                    "params": {
                        "packet": {
                            "name": "MOUSE_INPUT",
                            "id": 1,
                            "transport": {"type": "ble"},
                            "rate_hz": 125,
                            "endianness": "little",
                            "producer": "ring",
                            "consumers": ["computer"],
                            "raw": True,
                            "checksum": False,
                            "fields": [{"name": "buttons", "type": "uint8"}],
                        }
                    },
                },
            )
        )
        assert pkt_res["ok"] is True and pkt_res["packet"]["fixed_size"] == 1
        pkts = _payload(await client.call_tool("software_tool", {"project_id": pid, "action": "list_packets"}))
        assert len(pkts["packets"]) == 1 and pkts["packets"][0]["name"] == "MOUSE_INPUT"

        ret_res = _payload(
            await client.call_tool(
                "electrical_tool",
                {"project_id": pid, "action": "retire_component", "params": {"component": "EVQP7A01P", "reason": "Removed by buttonless change"}},
            )
        )
        assert c_res["id"] in ret_res["retired"]


def test_cli_commander_subcommands(tmp_path: Path, capsys):
    assert cli.main(["--data-dir", str(tmp_path), "create", "--name", "CLI Ring", "--aim", "Test CLI"]) == 0
    created = json.loads(capsys.readouterr().out)
    pid = created["id"]

    # team add
    assert cli.main(["--data-dir", str(tmp_path), "team", pid, "add", "Simulation", "--reason", "Add sim"]) == 0
    team_out = json.loads(capsys.readouterr().out)
    assert "Simulation" in team_out["team"]

    # electrical add_component + pending + retire
    assert cli.main(["--data-dir", str(tmp_path), "electrical", pid, "add_component", "--params", json.dumps({"part_number": "TEST-IC", "role": "Sensor", "confirm": False})]) == 0
    comp_out = json.loads(capsys.readouterr().out)
    cid = comp_out["id"]

    assert cli.main(["--data-dir", str(tmp_path), "pending", pid, "--types", "component"]) == 0
    pend_out = json.loads(capsys.readouterr().out)
    assert pend_out["count"] == 1 and pend_out["records"][0]["id"] == cid

    assert cli.main(["--data-dir", str(tmp_path), "retire", pid, "--ids", cid, "--reason", "Replaced in change 2"]) == 0
    ret_out = json.loads(capsys.readouterr().out)
    assert cid in ret_out["retired"]

    # changes list, tests summary, connections list
    assert cli.main(["--data-dir", str(tmp_path), "changes", pid, "list"]) == 0
    assert "changes" in json.loads(capsys.readouterr().out)

    assert cli.main(["--data-dir", str(tmp_path), "tests", pid, "summary"]) == 0
    assert isinstance(json.loads(capsys.readouterr().out), dict)

    assert cli.main(["--data-dir", str(tmp_path), "connections", "list"]) == 0
    assert "connections" in json.loads(capsys.readouterr().out)
