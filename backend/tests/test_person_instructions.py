"""The person's TASK instructions reach the department, ahead of queued results, and interface acknowledgements show in Your Actions."""
import asyncio

from buildanything import headquarters as hq
from buildanything import interfaces as itf
from buildanything.ledger import Actor, Ledger

HUMAN = Actor.human()


def _capture(monkeypatch):
    seen = []

    async def lead(ledger, gateway, department, text, services, follow_up=False, sent=None, **kwargs):
        seen.append({"department": department, "text": text, "follow_up": follow_up, "sent": sent})
        return ""

    monkeypatch.setattr(hq, "run_lead", lead)
    return seen


def test_a_task_instruction_is_delivered_once_with_the_latest_winning(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "p")
    led.append(HUMAN, "command.person", department="Mechanical", type="TASK", reason="Move the battery up 10 mm.")
    led.append(HUMAN, "command.person", department="Mechanical", type="TASK", reason="Resize the battery to 26 mm wide instead.")
    step = hq.next_action(led)
    assert step.startswith("task:Mechanical:") and hq.department_of(led, step) == "Mechanical"
    seen = _capture(monkeypatch)
    asyncio.run(hq.run_step(led, None, step, None))
    assert len(seen) == 1 and seen[0]["department"] == "Mechanical"
    text = seen[0]["text"]
    assert "2 instructions" in text and "latest one wins" in text and text.index("Move the battery") < text.index("Resize the battery")
    assert seen[0]["sent"]["type"] == "TASK" and len(seen[0]["sent"]["items"]) == 2
    nxt = hq.next_action(led)
    assert nxt is None or not nxt.startswith("task:")  # never delivered twice


def test_the_persons_instruction_goes_before_queued_results_and_carries_them(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "p")
    hq.queue_followup(led, "Mechanical", "Study 4 found no clear position.")
    led.append(HUMAN, "command.person", department="Mechanical", type="TASK", reason="Stop searching; resize the battery.")
    step = hq.next_action(led)
    assert step.startswith("task:Mechanical:")
    seen = _capture(monkeypatch)
    asyncio.run(hq.run_step(led, None, step, None))
    text = seen[0]["text"]
    assert text.index("Stop searching") < text.index("Study 4 found")
    nxt = hq.next_action(led)
    assert nxt is None or not nxt.startswith(("task:", "followup:"))  # the result went with the instruction


def test_a_busy_department_gets_its_instruction_when_it_finishes(tmp_path):
    led = Ledger(tmp_path / "p")
    led.append(HUMAN, "command.person", department="Electrical", type="TASK", reason="Enter the battery nets.")
    nxt = hq.next_action(led, busy={"Electrical"})
    assert nxt is None or not nxt.startswith("task:Electrical")
    assert hq.next_action(led).startswith("task:Electrical:")


def test_the_department_command_route_accepts_task_and_your_actions_lists_acknowledgements(tmp_path):
    from fastapi.testclient import TestClient
    from buildanything import api, providers

    root = tmp_path / "projects"
    root.mkdir()
    client = TestClient(api.create_app(root, secrets=providers.MemoryStore()))
    pid = client.post("/api/projects", json={"name": "Duck", "aim": "A duck", "scope": "S"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/hq/pause", json={"paused": True}).status_code == 200  # no agents start in the test
    assert client.post(f"/api/projects/{pid}/departments/Mechanical/command", json={"type": "TASK", "reason": ""}).status_code == 400
    assert client.post(f"/api/projects/{pid}/departments/Mechanical/command", json={"type": "TASK", "reason": "Resize the battery."}).json()["ok"]
    led = Ledger(root / pid)
    assert hq._person_tasks_due(led.events()) and list(hq._person_tasks_due(led.events())) == ["Mechanical"]

    itf.save_packet(led, {"name": "PING", "id": 1, "transport": {"type": "udp", "port": 9}, "producer": "laptop", "consumers": ["board"], "fields": [{"name": "n", "type": "uint8"}]}, HUMAN)
    acks = client.get(f"/api/projects/{pid}/inbox").json()["acks"]
    assert [(a["packet"], a["consumer"], a["version"]) for a in acks] == [("PING", "board", "1.0")]
    after = client.post(f"/api/projects/{pid}/inbox/ack", json={"packet": "PING", "consumer": "board"}).json()
    assert after["acks"] == []
    assert client.post(f"/api/projects/{pid}/inbox/ack", json={"packet": "PING", "consumer": "nobody"}).status_code == 400
