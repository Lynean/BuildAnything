"""Tests for the JSON CLI and new headless HTTP automation routes."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from buildanything import api, cli
from buildanything.ledger import Actor, Ledger


def test_cli_project_lifecycle_and_files(tmp_path, capsys):
    # Create project via CLI
    rc = cli.main(["--data-dir", str(tmp_path), "create", "--name", "CLI Rover", "--aim", "Drive on a desk.", "--limit", "12"])
    assert rc == 0
    created = json.loads(capsys.readouterr().out)
    pid = created["id"]
    assert created["name"] == "CLI Rover" and created["limitUsd"] == 12.0

    # List projects
    rc = cli.main(["--data-dir", str(tmp_path), "projects"])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["id"] == pid

    # Propose a record and batch confirm via CLI
    led = Ledger(tmp_path / pid)
    cid = led.propose(Actor.agent("electrical"), "component", part_number="TMP102", role="Temp sensor")
    rc = cli.main(["--data-dir", str(tmp_path), "confirm", pid, "--types", "component"])
    assert rc == 0
    confirmed = json.loads(capsys.readouterr().out)
    assert confirmed["confirmedCount"] == 1 and confirmed["confirmed"][0]["id"] == cid

    # Status + files + read
    (tmp_path / pid / "notes.txt").write_text("hello headless", encoding="utf-8")
    rc = cli.main(["--data-dir", str(tmp_path), "status", pid])
    assert rc == 0
    snap = json.loads(capsys.readouterr().out)
    assert snap["deliverables"]["components"] == 1

    rc = cli.main(["--data-dir", str(tmp_path), "read", pid, "notes.txt"])
    assert rc == 0
    read = json.loads(capsys.readouterr().out)
    assert read["content"] == "hello headless"

    # Unknown project returns non-zero and JSON error on stderr
    rc = cli.main(["--data-dir", str(tmp_path), "status", "does-not-exist"])
    assert rc == 1
    err = json.loads(capsys.readouterr().err)
    assert "error" in err


def test_http_api_headless_batch_and_net_routes(tmp_path):
    app = api.create_app(root=tmp_path, autorun=False)
    client = TestClient(app)

    pid = client.post("/api/projects", json={"name": "HTTP Bot", "aim": "Test batch routes."}).json()["id"]
    led = Ledger(tmp_path / pid)
    c1 = led.propose(Actor.agent("electrical"), "component", part_number="ATmega4809", role="MCU")
    c2 = led.propose(Actor.agent("electrical"), "component", part_number="FS5106B", role="Servo")

    r_batch = client.post(f"/api/projects/{pid}/records/confirm-batch", json={"record_types": ["component"]})
    assert r_batch.status_code == 200 and r_batch.json()["confirmedCount"] == 2

    r_net1 = client.post(
        f"/api/projects/{pid}/electrical/nets/upsert",
        json={"name": "GND_A", "kind": "ground", "nominal_v": 0.0, "members": [{"component": c1, "pin": "GND", "role": "gnd"}]},
    )
    r_net2 = client.post(
        f"/api/projects/{pid}/electrical/nets/upsert",
        json={"name": "GND_B", "kind": "ground", "nominal_v": 0.0, "members": [{"component": c2, "pin": "GND", "role": "gnd"}]},
    )
    assert r_net1.status_code == 200 and r_net2.status_code == 200

    r_merge = client.post(
        f"/api/projects/{pid}/electrical/nets/merge",
        json={"source_names": ["GND_A", "GND_B"], "target_name": "COMMON_GND"},
    )
    assert r_merge.status_code == 200 and r_merge.json()["memberCount"] == 2

    r_status = client.get(f"/api/projects/{pid}/status")
    assert r_status.status_code == 200 and r_status.json()["deliverables"]["nets"] == 1

    # GUI-only routes are gone
    assert client.get("/api/tabs").status_code == 404
    assert client.get("/api/terminals").status_code == 404
    assert client.get("/api/platform/converters").status_code == 404
