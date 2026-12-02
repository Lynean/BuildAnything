"""Unit tests for Batch D agent harness upgrades (D1–D6)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from buildanything import agent_specs, headquarters as hq, protocol, software
from buildanything.engine import BuildAnythingEngine
from buildanything.gateway import Gateway, LoopDetected, PRICES, TurnLimitReached, _Budget
from buildanything.ledger import Actor, Ledger


# ---- D1 & D4: Turn-limit trace, soft-landing warning, loop/thrash detector ----


def test_budget_soft_landing_and_loop_detection(tmp_path: Path):
    led = Ledger(tmp_path)
    led.append(Actor.human("owner"), "project.created", name="Harness", aim="Test budget hooks", scope="")
    budget = _Budget(PRICES["gpt-6.1-terra"], led, request_limit=6)

    # First ok tool call -> no hint, recorded in trace
    hint = budget.record_tool_outcome("read_code", {"path": "app.py"}, {"path": "app.py", "text": "x=1"})
    assert hint == ""
    assert len(budget.trace) == 1 and budget.trace[0]["ok"] is True

    # Two consecutive identical failing calls -> loop redirect hint
    h1 = budget.record_tool_outcome("run_simulation", {"command": ["bad.py"]}, {"ok": False, "error": "boom"})
    assert h1 == ""
    h2 = budget.record_tool_outcome("run_simulation", {"command": ["bad.py"]}, {"ok": False, "error": "boom"})
    assert "already ran this exact tool call" in h2

    # 3rd identical failure -> still warns; 4th -> LoopDetected with trace
    h3 = budget.record_tool_outcome("run_simulation", {"command": ["bad.py"]}, {"ok": False, "error": "boom"})
    assert "already ran this exact tool call" in h3
    with pytest.raises(LoopDetected) as exc_info:
        budget.record_tool_outcome("run_simulation", {"command": ["bad.py"]}, {"ok": False, "error": "boom"})
    assert len(exc_info.value.trace) == 5

    # Soft-landing warning when turns >= request_limit - 2
    budget2 = _Budget(PRICES["gpt-6.1-terra"], led, request_limit=6)
    budget2.turns = 4
    soft = budget2.record_tool_outcome("look_up_project", {}, {"status": "ok"})
    assert "turn(s) remaining" in soft


def test_out_of_turns_preserves_trace_in_partial_report():
    trace = [
        {"tool": "read_code", "args": "path=mujoco_interactive.py", "ok": True, "preview": "lines 1..80"},
        {"tool": "patch_code", "args": "path=mujoco_interactive.py", "ok": True, "preview": "['mujoco_interactive.py']"},
        {"tool": "run_simulation", "args": "command=['mujoco_interactive.py']", "ok": False, "preview": "TimeoutError"},
    ]
    exc = TurnLimitReached("This run stopped after too many steps.", trace=trace)
    report = hq._out_of_turns("Simulation", exc)
    assert report.type == "PARTIAL"
    assert len(report.done) == 2
    assert "patch_code" in report.done[1]
    assert "Tool trail before stop:" in report.details
    assert "TimeoutError" in report.needs[0].what


# ---- D2 & D3: Direct read_code, surgical patch_code, and scoped test_filter ----


def test_read_code_slice_and_patch_file_with_test_filter(tmp_path: Path):
    led = Ledger(tmp_path)
    human = Actor.human("owner")
    led.append(human, "project.created", name="Sim", aim="Test patch", scope="")
    dev = tmp_path / "firmware" / "simulation"
    (dev / "tests").mkdir(parents=True)
    (dev / "sim.py").write_text("VALUE = 1\ndef compute(x):\n    return x + VALUE\n", encoding="utf-8")
    (dev / "tests" / "test_fast.py").write_text(
        "import unittest, sim\n"
        "class FastTest(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(sim.compute(2), 12)\n",
        encoding="utf-8",
    )
    (dev / "tests" / "test_unrelated_broken.py").write_text(
        "import unittest\n"
        "class BrokenTest(unittest.TestCase):\n"
        "    def test_fail(self):\n"
        "        self.fail('unrelated legacy failure')\n",
        encoding="utf-8",
    )
    software.allow_autotest(led, "simulation", True, human)

    # read_code_slice returns numbered lines and blocks traversal
    sliced = software.read_code_slice(tmp_path, "simulation", "sim.py", 1, 2)
    assert sliced["total_lines"] == 3
    assert "1: VALUE = 1" in sliced["text"]
    assert "error" in software.read_code_slice(tmp_path, "simulation", "../secrets.txt")

    # patch_file with test_filter runs ONLY test_fast.py and passes!
    patched = software.patch_file(
        led, tmp_path, "simulation", "sim.py", "VALUE = 1", "VALUE = 10",
        Actor.agent("simulation"), test_filter="test_fast.py",
    )
    assert patched["ok"] is True, patched
    assert "Ran 1 test" in patched["tests"]

    # patch_file restores backup if an edit breaks imports
    bad = software.patch_file(
        led, tmp_path, "simulation", "sim.py", "VALUE = 10", "VALUE = 10\nraise RuntimeError('import boom')",
        Actor.agent("simulation"), test_filter="test_fast.py",
    )
    assert bad["ok"] is False
    assert bad.get("restored") is True
    assert "import boom" not in (dev / "sim.py").read_text(encoding="utf-8")


# ---- D5: Prompt-cache stable-first section ordering & bounded remembered() ----


def test_lead_inputs_put_static_sections_before_volatile():
    keys = list(agent_specs.LEAD_INPUTS.keys())
    for static_key in ("briefing", "skills", "services", "guidance_from_reception"):
        for volatile_key in ("department_state", "requests", "earlier_discussion", "command", "message"):
            assert keys.index(static_key) < keys.index(volatile_key), f"{static_key} should precede {volatile_key}"


def test_remembered_respects_max_chars():
    talk = [{"role": "you", "text": f"msg {i} " + ("x" * 450)} for i in range(50)]
    out = hq.remembered(talk, recent=10, max_chars=4000)
    assert len(out) <= 4200


# ---- D6: Per-call max_turns & tier clamping/pass-through ----


@pytest.mark.asyncio
async def test_run_lead_respects_max_turns_and_tier_overrides(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    proj = eng.create_project("Ring", aim="Overrides test", actor="owner")
    pid = proj["id"]
    led = eng.ledger(pid)
    captured = {}

    class CaptureGateway:
        async def run(self, **kwargs):
            captured.update(kwargs)
            return protocol.Report(
                type="DONE", done=["checked"], not_checked=[], provisional=[], needs=[],
                can_give_now=[], risk="", severity="none", safety=False, for_person="Checked.", details="",
            )

    eng.gateway = lambda _led: CaptureGateway()  # type: ignore[method-assign]
    await eng.talk_department(pid, "Software", "Quick status check", max_turns=99, tier="Fast", actor="owner")
    assert captured["request_limit"] == 24  # clamped to max 24
    assert captured["tier"] == "Fast"

    await eng.talk_department(pid, "Software", "Tiny check", max_turns=1, tier="Deep", actor="owner")
    assert captured["request_limit"] == 4  # clamped to min 4
    assert captured["tier"] == "Deep"


def test_electrical_list_nets_and_save_deliverable(tmp_path: Path):
    from buildanything import deliverables

    led = Ledger(tmp_path)
    human = Actor.human("owner")
    led.append(human, "project.created", name="Ring", aim="EE tools test", scope="")
    c1 = led.propose(Actor.agent("electrical"), "component", part_number="NRF52832", role="MCU", fills="MCU", generic=False, datasheet_url="", category="microcontroller")
    c2 = led.propose(Actor.agent("electrical"), "component", part_number="BMI270", role="IMU", fills="IMU", generic=False, datasheet_url="", category="module")
    led.append(human, "record.confirmed", id=c1)
    led.append(human, "record.confirmed", id=c2)
    n1 = led.propose(Actor.agent("electrical"), "net", name="I2C_SDA", kind="i2c", nominal_v=2.8, members=[
        {"component": c1, "pin": "P0.26", "role": "io", "refdes": "U1"},
        {"component": c2, "pin": "SDI", "role": "io", "refdes": "U2"},
    ])
    led.append(human, "record.confirmed", id=n1)

    tools = {getattr(t, "__name__", ""): t for t in hq._lead_tools(led, None, "Electrical", hq.Services(tmp_path))}  # type: ignore[arg-type]
    assert "list_nets" in tools and "save_deliverable" in tools
    net_info = tools["list_nets"]()
    assert net_info["confirmed_count"] == 1
    assert net_info["nets"][0]["name"] == "I2C_SDA"
    assert net_info["nets"][0]["members"][0]["refdes"] == "U1"
    assert isinstance(net_info["compatibility"], list)

    saved = tools["save_deliverable"]("wiring_handoff.md", "# Pin-level handoff\n- I2C_SDA: U1.P0.26 -> U2.SDI\n")
    assert saved["saved"] == "electronics/deliverables/wiring_handoff.md"
    idx = deliverables.index(led)
    assert any(f["path"] == "electronics/deliverables/wiring_handoff.md" for f in idx["files"])
    read_back = deliverables.read(led, "electronics/deliverables/wiring_handoff.md")
    assert "U1.P0.26 -> U2.SDI" in read_back["text"]
