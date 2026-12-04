"""Batch H tests: Parallel Read-Only Interactive Mentor + Zero-Gradient Colored-Outline UI."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildanything import cobuilder, headquarters as hq, mentor
from buildanything.api import create_app
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, Ledger


def test_ui_has_zero_gradients_and_interactive_mentor_controls():
    import re

    ui_dir = Path(__file__).resolve().parents[1] / "buildanything" / "ui"
    css = (ui_dir / "styles.css").read_text(encoding="utf-8")
    html = (ui_dir / "index.html").read_text(encoding="utf-8")
    js = (ui_dir / "app.js").read_text(encoding="utf-8")

    # Strict Night-Factory UI invariants: ZERO gradients, ZERO box-shadow glows, ZERO emojis
    assert "gradient(" not in css.lower(), "Found forbidden CSS gradient in styles.css"
    assert "box-shadow" not in css.lower(), "Found forbidden glow/box-shadow in styles.css"
    non_ascii_pat = re.compile(r"[^\x00-\x7f]")
    for name, content in (("styles.css", css), ("index.html", html), ("app.js", js)):
        assert not non_ascii_pat.search(content), f"Found emoji or non-ASCII symbol in {name}"
    assert ".mentor-drawer" in css and ".mentor-card" in css and ".concept-chip" in css
    assert 'id="mentorDrawer"' in html and 'id="mentorGeneralForm"' in html and 'id="btnMentorAuto"' in html
    assert "renderMentor" in js and "askMentorQuestion" in js and "/mentor/ask" in js


@pytest.mark.asyncio
async def test_parallel_mentor_triggers_on_department_and_cobuilder_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BUILDANYTHING_MENTOR_LOCAL_ONLY", "1")
    eng = BuildAnythingEngine(tmp_path)
    proj = eng.create_project(
        name="Mentor Test Bot",
        aim="Test parallel non-blocking Mentor explanations",
        gate_profile="advisory",
        builder_mode="hybrid",
        actor="human",
    )
    led = eng.ledger(proj["id"])

    # Write a source file with a top-of-file description block
    mod = led.root / "software" / "planner.py"
    mod.parent.mkdir(parents=True, exist_ok=True)
    mod.write_text(
        '"""Collision-free path planner using 45-degree chamfered safety margins.\n\n'
        'Runs deterministically on CPU so motion timing stays predictable.\n"""\n'
        "def plan():\n    return True\n",
        encoding="utf-8",
    )

    # Trigger via Co-Builder deliverable inside active event loop -> spawns parallel Mentor task
    res = cobuilder.log_work(
        led,
        kind="deliverable",
        title="Collision-Free Path Planner",
        summary_text="Implemented deterministic path planner with safety margins.",
        files=["software/planner.py"],
        department="Software",
        actor=Actor.agent("external_ai"),
    )
    assert res["ok"] is True

    # Wait briefly for the parallel background task to finish (offline fallback runs in <50ms)
    for _ in range(40):
        snap = mentor.summary(led)
        if snap["notes"]:
            break
        await asyncio.sleep(0.05)

    snap = mentor.summary(led)
    assert len(snap["notes"]) == 1
    note = snap["notes"][0]
    assert note["triggerEventId"] == res["eventId"]
    assert note["department"] == "Software"
    assert "software/planner.py" in note["files"]
    # Verify it actually read the module's top-of-file description block
    combined = " ".join(note["whatHappened"]) + " " + note["reasoning"]
    assert "chamfered safety margins" in combined.lower() or "planner.py" in combined.lower()

    # Also verify headquarters._say triggers Mentor in parallel for assistant replies
    hq._say(
        led,
        "Electrical",
        "assistant",
        "Selected SY8089AAAC 2A synchronous buck converter over an LDO to avoid thermal dissipation at 5V to 3.3V.",
    )
    for _ in range(40):
        snap2 = mentor.summary(led)
        if len(snap2["notes"]) >= 2:
            break
        await asyncio.sleep(0.05)

    snap2 = mentor.summary(led)
    assert len(snap2["notes"]) >= 2
    assert any(n["department"] == "Electrical" for n in snap2["notes"])

    # Verify interactive Q&A attaches to the note and searches project files
    qa_res = await mentor.ask_mentor(
        led,
        "Why did planner.py use chamfered safety margins?",
        note_id=note["id"],
        use_llm=False,
    )
    assert qa_res["ok"] is True
    assert "planner.py" in qa_res["answer"] or "safety margins" in qa_res["answer"].lower()
    reloaded = mentor.summary(led)
    target_note = next(n for n in reloaded["notes"] if n["id"] == note["id"])
    assert len(target_note["qa"]) == 1
    assert target_note["qa"][0]["question"].startswith("Why did planner.py")


def test_mentor_http_api_config_explain_ask_and_sse(tmp_path: Path):
    app = create_app(root=tmp_path, autorun=False)
    client = TestClient(app)

    p = client.post(
        "/api/projects",
        json={"name": "API Mentor Project", "aim": "Verify Mentor HTTP endpoints", "gate_profile": "advisory"},
    ).json()
    pid = p["id"]

    # Disable auto_explain first so we can verify manual backfill & config persistence
    cfg_res = client.post(
        f"/api/projects/{pid}/mentor/config",
        json={"enabled": True, "auto_explain": False, "depth": "engineer"},
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["config"]["depth"] == "engineer"
    assert cfg_res.json()["config"]["auto_explain"] is False

    # Log a deliverable while auto_explain is off
    ev = client.post(
        f"/api/projects/{pid}/cobuilder/log",
        json={
            "kind": "deliverable",
            "title": "USB-C Power Stage",
            "summary": "Added USBLC6 ESD protection and SY8089 buck regulator.",
            "department": "Electrical",
        },
    ).json()
    assert ev["ok"] is True

    # Manually trigger Mentor explain via HTTP
    exp = client.post(
        f"/api/projects/{pid}/mentor/explain",
        json={"event_id": ev["eventId"], "use_llm": False},
    )
    assert exp.status_code == 200
    notes = exp.json()["notes"]
    assert len(notes) == 1
    assert notes[0]["depth"] == "engineer"
    assert notes[0]["department"] == "Electrical"

    # Ask an interactive follow-up via HTTP
    ask = client.post(
        f"/api/projects/{pid}/mentor/ask",
        json={"note_id": notes[0]["id"], "question": "Why SY8089 instead of an LDO?", "use_llm": False},
    )
    assert ask.status_code == 200
    assert ask.json()["ok"] is True

    # Verify /workflow and SSE stream include live mentor payload
    wf = client.get(f"/api/projects/{pid}/workflow")
    assert wf.status_code == 200
    assert len(wf.json()["mentor"]["notes"]) == 1

    sse = client.get(f"/api/projects/{pid}/events/stream?once=true")
    assert sse.status_code == 200
    assert '"mentor"' in sse.text
