"""The MCP server's engine forwards to Mission Control (fresh code) when it runs on the same data folder."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildanything import api, engine_proxy
from buildanything.engine import BuildAnythingEngine, EngineError


class ViaTestClient(engine_proxy.ForwardingEngine):
    """The real proxy, with HTTP going through FastAPI's test client instead of a socket."""

    def __init__(self, local, client):
        super().__init__(local, api="http://testserver")
        self.client = client
        self.forwarded: list[str] = []

    def _mission_control(self) -> bool:
        info = self.client.get("/api/engine/ping").json()
        return Path(info["root"]).resolve() == Path(self._local.root).resolve()

    def _post(self, method, args, kwargs):
        self.forwarded.append(method)
        out = self.client.post("/api/engine/call", json={"method": method, "args": list(args), "kwargs": kwargs}).json()
        if not out.get("ok"):
            raise EngineError(out["error"])
        return out["result"]


def test_calls_go_to_mission_control_on_the_same_data_folder(tmp_path: Path) -> None:
    client = TestClient(api.create_app(root=tmp_path, autorun=False))
    eng = ViaTestClient(BuildAnythingEngine(root=tmp_path), client)
    created = eng.create_project(name="Lamp", aim="A desk lamp", scope="Electrical")
    assert eng.forwarded == ["create_project"] and created["id"]
    assert [p["id"] for p in eng.list_projects()] == [created["id"]]
    with pytest.raises(EngineError):
        eng.control_project(created["id"], "no_such_action", {})
    assert eng.root == tmp_path  # attributes stay local


def test_a_different_data_folder_or_unknown_method_is_not_forwarded(tmp_path: Path) -> None:
    client = TestClient(api.create_app(root=tmp_path / "other", autorun=False))
    eng = ViaTestClient(BuildAnythingEngine(root=tmp_path / "mine"), client)
    eng.list_projects()
    assert eng.forwarded == []
    refused = client.post("/api/engine/call", json={"method": "ledger", "args": ["x"]}).json()
    assert refused["ok"] is False


def test_async_calls_are_forwarded_too(tmp_path: Path) -> None:
    client = TestClient(api.create_app(root=tmp_path, autorun=False))
    eng = ViaTestClient(BuildAnythingEngine(root=tmp_path), client)
    pid = eng.create_project(name="Lamp", aim="A", scope="Electrical")["id"]
    out = asyncio.run(eng.software_action(pid, "summary", {}))
    assert "software_action" in eng.forwarded and isinstance(out, dict)


def test_the_inbox_lists_every_waiting_item_and_decides_each_by_id(tmp_path: Path) -> None:
    from buildanything import services
    from buildanything.ledger import Actor

    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Lamp", aim="A desk lamp", scope="Electrical")["id"]
    led = eng.ledger(pid)
    req = led.propose(Actor.agent("controller"), "requirement", key="R-9", text="Runs for two hours on battery")
    services.ask(eng.app_ledger, pid, "Software", "Run native tests", "Build and run the host C++ tests for the driver")
    inbox = asyncio.run(eng.inbox_action(pid, "list"))
    kinds = {i["id"]: i["kind"] for i in inbox["items"]}
    ask_id = next(i for i, k in kinds.items() if k == "tool_ask")
    assert kinds[req] == "record"
    out = asyncio.run(eng.inbox_action(pid, "decide", {"decisions": [
        {"id": req, "decision": "approve"}, {"id": ask_id, "decision": "close", "reason": "Done by hand"},
        {"id": ask_id, "decision": "approve"}, {"id": "nope", "decision": "approve"}]}))
    assert out["ok"] == 2 and out["failed"] == 2
    assert led.state().records[req]["status"] == "confirmed" and not any(i["kind"] == "tool_ask" for i in asyncio.run(eng.inbox_action(pid))["items"])


def test_stale_writes_and_tool_requests_drop_out(tmp_path: Path, monkeypatch) -> None:
    import datetime as dt

    from buildanything import cloud, services
    from buildanything.ledger import Actor, Ledger

    app = Ledger(tmp_path / "_app")
    real_now = dt.datetime.now(dt.timezone.utc)
    store = cloud.Store.__new__(cloud.Store)
    store.ledger = app
    old = app.append(Actor.agent("mechanical"), "conn.write_requested", project="p", department="Mechanical", id="cad", operation="run_script", params={}, why="first try")
    newer = app.append(Actor.agent("mechanical"), "conn.write_requested", project="p", department="Mechanical", id="cad", operation="run_script", params={}, why="corrected")
    other = app.append(Actor.agent("mechanical"), "conn.write_requested", project="p", department="Mechanical", id="cad", operation="export", params={}, why="export")
    status = {r["request"]: r["status"] for r in store.requests()}
    assert status == {old["id"]: "waiting", newer["id"]: "waiting", other["id"]: "waiting"}
    services.ask(app, "p", "Software", "Run native tests", "Build and run the host C++ tests for the driver")
    assert len(services.asks(app)) == 1

    class Later(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return real_now + dt.timedelta(days=15)

    monkeypatch.setattr(dt, "datetime", Later)
    assert services.asks(app) == [] and all(r["status"] == "expired" for r in store.requests())


def test_agent_parameter_spellings_are_filled_in_without_overwriting() -> None:
    from buildanything.engine import agent_params

    out = agent_params({"requestId": "r1", "component": "c9", "reason": "x", "request": "keep", "limit": 5})
    assert out["request_id"] == "r1" and out["request"] == "keep" and out["component_id"] == "c9" and "limit_id" not in out


def test_mcp_results_carry_a_short_status_but_get_project_status_is_whole() -> None:
    from buildanything.mcp_server import _SlimResults

    full = {"currentGate": "G4", "blockers": [f"b{i}" for i in range(9)], "openQuestions": [1], "aim": "x" * 600, "spentUsd": 3.0}

    class Eng:
        def status_snapshot(self, pid):
            return full

        def confirm_records(self, pid, params=None):
            return {"confirmed": [], "status": full, "params": params}

    eng = _SlimResults(Eng())
    out = eng.confirm_records("p", params={"recordIds": "a"})
    assert out["status"]["blockerCount"] == 9 and len(out["status"]["blockers"]) == 3 and "aim" not in out["status"]
    assert out["params"]["record_ids"] == "a" and eng.status_snapshot("p") is full
