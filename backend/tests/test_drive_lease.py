"""One driver per project: a second caller waits for, or skips, the run already going, and a dead holder is taken over."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from buildanything import drivelease, headquarters as hq
from buildanything.ledger import Actor, Ledger


def test_only_one_driver_holds_a_project(tmp_path: Path) -> None:
    assert drivelease.acquire(tmp_path, "Mission Control")
    assert not drivelease.acquire(tmp_path, "CLI")  # a second loop in the same process is refused too
    assert drivelease.holder(tmp_path)["who"] == "Mission Control"
    drivelease.release(tmp_path)
    assert drivelease.holder(tmp_path) is None and drivelease.acquire(tmp_path, "CLI")
    drivelease.release(tmp_path)


def test_a_lease_left_by_a_dead_process_is_taken_over(tmp_path: Path) -> None:
    path = tmp_path / ".cache" / "drive.lease"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"pid": 999999, "who": "crashed server", "at": time.time()}))
    assert drivelease.holder(tmp_path) is None
    assert drivelease.acquire(tmp_path, "CLI")
    drivelease.release(tmp_path)


def test_a_second_advance_waits_for_the_first_instead_of_driving(tmp_path: Path, monkeypatch) -> None:
    led = Ledger(tmp_path)
    led.append(Actor.human("owner"), "project.created", name="P", aim="A", scope="S")
    started: list[str] = []

    async def slow_loop(ledger, gateway, services, guard=None, *, immediate=False, max_steps=0, lease=lambda: None, over_budget=lambda: False):
        started.append("run")
        await asyncio.sleep(0.3)

    monkeypatch.setattr(hq, "_advance", slow_loop)

    async def both():
        first = asyncio.create_task(hq.advance(led, None, None, who="Mission Control"))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        second = await hq.advance(led, None, None, who="CLI", wait_for_other=True)  # type: ignore[arg-type]
        return await first, second

    monkeypatch.setattr(asyncio, "sleep", _fast_sleep(asyncio.sleep))
    first, second = asyncio.run(both())
    assert started == ["run"] and first["drove"] and not second["drove"] and second["driver"] == "Mission Control" and second["waited"]
    assert drivelease.holder(tmp_path) is None


def _fast_sleep(real):
    async def sleep(seconds, *a, **k):
        return await real(min(seconds, 0.05), *a, **k)
    return sleep


def test_a_round_stops_starting_work_at_its_spend_cap(tmp_path: Path, monkeypatch) -> None:
    led = Ledger(tmp_path)
    led.append(Actor.human("owner"), "project.created", name="P", aim="A", scope="S")
    ran: list[str] = []
    monkeypatch.setattr(hq, "next_action", lambda ledger, *a, **k: "concept")
    monkeypatch.setattr(hq, "label_for", lambda action: action)
    monkeypatch.setattr(hq, "department_of", lambda ledger, action: None)

    async def step(ledger, gateway, action, services):
        ran.append(action)
        ledger.append(Actor.system("gateway"), "spend.recorded", agent="x", area="Headquarters", tier="Fast", model="m", usd=0.4, requests=1)

    monkeypatch.setattr(hq, "run_step", step)
    out = asyncio.run(hq.advance(led, None, None, immediate=True, max_steps=10, max_usd=1.0))  # type: ignore[arg-type]
    assert len(ran) == 3 and out["stoppedAtCap"] and out["spentUsd"] >= 1.0
