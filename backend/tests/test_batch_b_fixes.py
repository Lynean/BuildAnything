"""Unit tests for Batch B fixes: BOM dedup, record retirement, interface device brief & alias support."""
from __future__ import annotations

import json
from pathlib import Path

from buildanything import designneeds, headquarters as hq, interfaces, mechanical
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, Ledger


def test_bom_dedup_covers_imu_usb_switch_and_explicit_link(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    proj = eng.create_project("Ring", aim="BOM dedup test", actor="owner")
    pid = proj["id"]
    led = eng.ledger(pid)
    who = Actor.human("owner")

    imu_id = led.propose(who, "component", part_number="LSM6DSOXTR", role="Six-axis IMU")
    usb_id = led.propose(who, "component", part_number="USB4085-GF-A", role="USB-C receptacle")
    sw_id = led.propose(who, "component", part_number="EVQP7A01P", role="Tactile push-button switch")
    pad_id = led.propose(who, "component", part_number="M-13-TOUCH-PAD", role="Capacitive touch foil")
    for cid in (imu_id, usb_id, sw_id, pad_id):
        led.append(who, "record.confirmed", id=cid)

    # Mechanical envelope parts matching regex groups + 1 explicit covers_component + 1 unique bought mechanical part
    mechanical.add_part(led, {"number": "M-01", "name": "Silicone sizing liner", "material": "Silicone", "process": "bought", "qty": 1}, who)
    mechanical.add_part(led, {"number": "M-02", "name": "Six-axis IMU envelope", "material": "LGA", "process": "bought", "qty": 1}, who)
    mechanical.add_part(led, {"number": "M-03", "name": "USB-C receptacle body", "material": "Steel", "process": "bought", "qty": 1}, who)
    mechanical.add_part(led, {"number": "M-04", "name": "Tactile switch envelope", "material": "LCP", "process": "bought", "qty": 2}, who)
    p5 = led.propose(who, "part", number="M-05", name="Curved thumb sensor insert", material="FPC", process="bought", qty=1, covers_component="M-13-TOUCH-PAD")
    led.append(who, "record.confirmed", id=p5)

    state = led.state()
    parts = mechanical.current_parts(state)
    buy_list = designneeds.to_buy(state, parts)
    assert "LSM6DSOXTR" in buy_list
    assert "Six-axis IMU envelope" not in buy_list
    assert "USB-C receptacle body" not in buy_list
    assert "Tactile switch envelope" not in buy_list
    assert "Curved thumb sensor insert" not in buy_list
    assert "Silicone sizing liner" in buy_list

    # Retiring obsolete switch removes it from to_buy and estimated_total
    led.propose(Actor.agent("procurement"), "price", part="evqp7a01p", label="EVQP7A01P", unit_price=1.50, quantity=2, pack_size=1, needed=2, currency="USD", rate=1.0, rate_to="USD", supplier="DigiKey", url="https://example.com")
    led.propose(Actor.agent("procurement"), "price", part="lsm6dsoxtr", label="LSM6DSOXTR", unit_price=4.00, quantity=1, pack_size=1, needed=1, currency="USD", rate=1.0, rate_to="USD", supplier="DigiKey", url="https://example.com")
    before_total = designneeds.estimated_total(led.state(), mechanical.current_parts(led.state()), "USD")
    assert before_total == 7.0

    res = eng.retire_records(pid, [sw_id], reason="Change 4 removed mechanical tactile buttons", change_id="chg_4", actor="owner")
    assert res["retired"] == [sw_id]
    after_total = designneeds.estimated_total(led.state(), mechanical.current_parts(led.state()), "USD")
    assert after_total == 4.0
    assert "EVQP7A01P" not in designneeds.to_buy(led.state(), mechanical.current_parts(led.state()))


def test_software_own_state_lists_required_interface_devices_and_unwired_accepts_simulates_alias(tmp_path: Path):
    led = Ledger(tmp_path)
    who = Actor.human("owner")
    led.append(who, "project.created", name="Ring", aim="BLE HID mouse", scope="")
    interfaces.save_packet(
        led,
        {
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
        },
        who,
    )

    own = hq._own_state(led, "Software", hq.Services(papers=None))  # type: ignore[arg-type]
    req = own["required_interface_devices"]
    assert req["ring"]["folder"] == "firmware/ring/" and "MOUSE_INPUT" in req["ring"]["send"]
    assert req["computer"]["folder"] == "firmware/computer/" and "MOUSE_INPUT" in req["computer"]["read"]

    # Initially both ring and computer are unwired
    gaps = interfaces.unwired(tmp_path, led.state())
    assert len(gaps) == 2

    # A combined simulator declaring simulates: ["ring", "computer"] satisfies both when it encodes & decodes
    sim_dir = tmp_path / "firmware" / "ring-sim"
    sim_dir.mkdir(parents=True)
    (sim_dir / "device.json").write_text(json.dumps({"simulates": ["ring", "computer"]}), encoding="utf-8")
    (sim_dir / "app.py").write_text(
        "def run(pkt_cls):\n    raw = MouseInput(buttons=1).encode()\n    return MouseInput.decode(raw)\n",
        encoding="utf-8",
    )
    assert interfaces.unwired(tmp_path, led.state()) == []
