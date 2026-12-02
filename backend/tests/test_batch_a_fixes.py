"""Unit tests for Batch A fixes: .venv python resolution, refdes pin checks, raw packets, cross-process ledger lock."""
from __future__ import annotations

import multiprocessing
import os
from pathlib import Path

from buildanything import codegen, compat, interfaces, software
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, Ledger


# ---- A1: run_command .venv Python resolution ----


def test_run_command_python_invoker_uses_project_venv(tmp_path: Path):
    led = Ledger(tmp_path)
    human = Actor.human("owner")
    led.append(human, "project.created", name="Sim", aim="Test venv python", scope="")
    dev = tmp_path / "firmware" / "simulation"
    dev.mkdir(parents=True)
    (dev / "check_py.py").write_text("import sys; print(sys.executable)\n", encoding="utf-8")
    software.allow_autotest(led, "simulation", True, human)

    # Create a real lightweight project venv (or let device_python create it)
    res_direct = software.run_command(led, tmp_path, "simulation", ["python", "check_py.py"], human)
    assert res_direct["ok"], res_direct["output"]
    expected_venv = str((tmp_path / ".venv").resolve()).lower()
    assert expected_venv in res_direct["output"].strip().lower()

    # Also test `python -m unittest` resolves inside project .venv
    (dev / "test_env.py").write_text(
        "import sys, unittest\n"
        "class T(unittest.TestCase):\n"
        "    def test_venv(self):\n"
        "        self.assertIn('.venv', sys.executable.lower())\n",
        encoding="utf-8",
    )
    res_mod = software.run_command(led, tmp_path, "simulation", ["python", "-m", "unittest", "test_env.py"], human)
    assert res_mod["ok"], res_mod["output"]


# ---- A2: Multi-instance passives (refdes) ----


def test_check_pins_allows_distinct_refdes_and_catches_same_refdes(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    proj = eng.create_project("Ring", aim="Test refdes", actor="owner")
    pid = proj["id"]
    c_cap = eng.electrical_action_sync if hasattr(eng, "electrical_action_sync") else None
    del c_cap
    led = eng.ledger(pid)
    who = Actor.human("owner")
    cap_id = led.propose(who, "component", part_number="GRM21BR61A106KE19L", role="10uF cap")
    mcu_id = led.propose(who, "component", part_number="nRF52840", role="MCU")
    led.append(who, "record.confirmed", id=cap_id)
    led.append(who, "record.confirmed", id=mcu_id)

    # Distinct refdes C1 and C2 on different power rails -> PASS (0 pin conflicts)
    eng.upsert_net(
        pid, "USB_VBUS", "power", 5.0,
        [
            {"component": mcu_id, "pin": "VBUS", "role": "power_out"},
            {"component": cap_id, "pin": "1", "role": "power_in", "refdes": "C1"},
        ],
        actor="owner",
    )
    eng.upsert_net(
        pid, "VDD_3V3", "power", 3.3,
        [
            {"component": mcu_id, "pin": "VDD", "role": "power_out"},
            {"component": cap_id, "pin": "1", "role": "power_in", "refdes": "C2"},
        ],
        actor="owner",
    )
    checks = compat.run_checks(led.state())
    pin_conflicts = [c for c in checks if c["rule"] == "Pin conflict"]
    assert pin_conflicts == []

    # Same refdes C1 pin 1 on a third net -> FAIL with (C1) in message
    eng.upsert_net(
        pid, "VDD_1V8", "power", 1.8,
        [
            {"component": mcu_id, "pin": "VDDH", "role": "power_out"},
            {"component": cap_id, "pin": "1", "role": "power_in", "refdes": "C1"},
        ],
        actor="owner",
    )
    checks = compat.run_checks(led.state())
    pin_conflicts = [c for c in checks if c["rule"] == "Pin conflict"]
    assert len(pin_conflicts) == 1
    assert "(C1)" in pin_conflicts[0]["message"]

    # merge_nets preserves distinct refdes instances on GND
    eng.upsert_net(
        pid, "GND_A", "ground", 0.0,
        [{"component": cap_id, "pin": "2", "role": "gnd", "refdes": "C1"}],
        actor="owner",
    )
    eng.upsert_net(
        pid, "GND_B", "ground", 0.0,
        [{"component": cap_id, "pin": "2", "role": "gnd", "refdes": "C2"}],
        actor="owner",
    )
    merged = eng.merge_nets(pid, ["GND_A", "GND_B"], "GND", actor="owner")
    assert merged["memberCount"] == 2
    gnd_net = next(n for n in led.state().of_type("net", "confirmed") if n["fields"]["name"] == "GND")
    assert {m.get("refdes") for m in gnd_net["fields"]["members"]} == {"C1", "C2"}


# ---- A3: Expose raw & checksum in PacketOut / definition_from ----


def test_raw_ble_hid_packet_round_trip(tmp_path: Path):
    out = interfaces.PacketOut(
        name="MOUSE_INPUT",
        id=1,
        transport_type="ble",
        port=None,
        rate_hz=125.0,
        endianness="little",
        producer="ring",
        consumers=["computer"],
        chunked=False,
        raw=True,
        checksum=False,
        note="5-byte standard BLE HID mouse report",
        fields=[
            interfaces.FieldOut(name="buttons", type="uint8", unit=None, note="bitmask", const=None, min=0, max=7, sentinel=None, enum_names=[], enum_values=[]),
            interfaces.FieldOut(name="dx", type="int8", unit=None, note=None, const=None, min=-127, max=127, sentinel=None, enum_names=[], enum_values=[]),
            interfaces.FieldOut(name="dy", type="int8", unit=None, note=None, const=None, min=-127, max=127, sentinel=None, enum_names=[], enum_values=[]),
            interfaces.FieldOut(name="wheel", type="int8", unit=None, note=None, const=None, min=-127, max=127, sentinel=None, enum_names=[], enum_values=[]),
            interfaces.FieldOut(name="hwheel", type="int8", unit=None, note=None, const=None, min=-127, max=127, sentinel=None, enum_names=[], enum_values=[]),
        ],
    )
    defn = interfaces.definition_from(out)
    assert defn["raw"] is True
    assert defn["checksum"] is False

    led = Ledger(tmp_path)
    who = Actor.human("owner")
    led.append(who, "project.created", name="Ring", aim="BLE mouse", scope="")
    saved = interfaces.save_packet(led, defn, who)
    interfaces.regenerate(tmp_path, led.state())
    assert saved["header_size"] == 0
    assert saved["fixed_size"] == 5
    assert saved["checksum"] is False

    py_mod = interfaces.load_python(tmp_path)
    pkt = py_mod.MouseInput(buttons=1, dx=-12, dy=34, wheel=-2, hwheel=1)
    wire_bytes = pkt.encode()
    assert len(wire_bytes) == 5
    decoded = py_mod.MouseInput.decode(wire_bytes)
    assert decoded == pkt

    c_text = interfaces.generated_text(tmp_path, "ba_packets.h")
    assert "#define BA_MOUSE_INPUT_SIZE 5" in c_text
    ts_text = interfaces.generated_text(tmp_path, "packets.ts")
    assert "export const MOUSE_INPUT_SIZE = 5;" in ts_text


# ---- A4: Cross-process OS file lock on Ledger.append ----


def _mp_append_worker(root_str: str, worker_id: int, count: int) -> None:
    led = Ledger(Path(root_str))
    actor = Actor.system(f"worker_{worker_id}")
    for i in range(count):
        led.append(actor, "bench.tick", worker=worker_id, seq=i)


def test_ledger_cross_process_concurrent_append(tmp_path: Path):
    led = Ledger(tmp_path)
    led.append(Actor.human("owner"), "project.created", name="Concurrent", aim="Lock test", scope="")

    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_mp_append_worker, args=(str(tmp_path), w, 25)) for w in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=30)
        assert p.exitcode == 0

    events = led.events()
    assert len(events) == 1 + 4 * 25
    by_worker = {}
    for e in events:
        if e["kind"] == "bench.tick":
            by_worker.setdefault(e["data"]["worker"], set()).add(e["data"]["seq"])
    assert len(by_worker) == 4
    for w in range(4):
        assert by_worker[w] == set(range(25))
