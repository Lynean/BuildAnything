"""Regression tests for blockers uncovered during the Camera Arm end-to-end run."""
from __future__ import annotations

from pathlib import Path

from buildanything import datasheets as ds, devicefacts as df, documents as docs, gatereport, geometry, headquarters as hq
from buildanything.ledger import Actor, Ledger

HUMAN = Actor.human()


def test_raw_text_files_not_flagged_as_undescribed_code(tmp_path: Path):
    led = Ledger(tmp_path)
    led.append(HUMAN, "project.created", name="Arm", aim="Track color", scope="Desk")
    dev = tmp_path / "firmware" / "desktop"
    dev.mkdir(parents=True)
    (dev / "config.json").write_text('{"port": "COM3"}\n', encoding="utf-8")
    (dev / "README.md").write_text("# Desktop tracker\n", encoding="utf-8")
    (dev / "app.py").write_text(
        '# @block {"title": "Main", "description": "Starts the tracker app.", "takes": "", "gives": "", "based_on": [], "components": [], "owner": "Software", "whole_file": true, "hash": "'
        + __import__("buildanything.firmware", fromlist=["code_hash"]).code_hash("print('ok')")
        + '"}\nprint(\'ok\')\n# @end\n',
        encoding="utf-8",
    )
    blockers = gatereport.blockers("G4", led.state(), led)
    assert not any("up-to-date description" in text for _owner, text in blockers)


def test_undescribed_code_names_file_and_owner(tmp_path: Path):
    from buildanything import shape

    led = Ledger(tmp_path)
    led.append(HUMAN, "project.created", name="Arm", aim="Track color", scope="Desk")
    shape.set_shape(led, ["Software", "Simulation"], None, "test", HUMAN)
    sim = tmp_path / "firmware" / "simulation"
    sim.mkdir(parents=True)
    (sim / "run.py").write_text("print('undescribed')\n", encoding="utf-8")
    blockers = gatereport.blockers("G4", led.state(), led)
    hits = [(owner, text) for owner, text in blockers if "up-to-date description" in text]
    assert hits and hits[0][0] == "Simulation" and "simulation/run.py" in hits[0][1]


def test_device_facts_normalizes_servo_pulse_and_mass_tolerance():
    assert df.bare_number("pulse_range_us", "500→2500 μsec") == "500-2500"
    assert df.bare_number("pulse_range_us", "500µs ~ 2500µs") == "500-2500"
    assert df.bare_number("pulse_range_us", "500 to 2500 us") == "500-2500"
    assert df.bare_number("mass_g", "41.5±1 g") == "41.5"
    assert df.bare_number("mass_g", "55 +/- 2 grams") == "55"
    f_pulse = df.FactOut(key="pulse_range_us", value=df.bare_number("pulse_range_us", "500→2500 μsec"), quote="Pulse Width 500→2500 μsec")
    f_mass = df.FactOut(key="mass_g", value=df.bare_number("mass_g", "41.5±1 g"), quote="Weight 41.5±1 g")
    assert df.valid(f_pulse) is None
    assert df.valid(f_mass) is None


def test_datasheets_select_pages_handles_servo_and_psu_specs_and_nfkc():
    psu_pages = [
        "60W AC-DC Reliable Green Industrial Adaptor GST60A series",
        "SPECIFICATION\nDC VOLTAGE 5V\nRATED CURRENT 6A\nRATED POWER (max.) 30W",
        "Mechanical Specification\nDerating Curve",
    ]
    assert 1 in ds.select_pages(psu_pages)
    servo_pages = [
        "PRODUCT SPECIFICATION MODEL: FS5106B",
        "Interface Definition\nControl signal parameter\nPulse Width 500us-2500us\nSignal high Voltage 2V-5V",
    ]
    assert 1 in ds.select_pages(servo_pages)
    # Fullwidth/math unicode digits normalized via NFKC
    row = ds.Row(kind="reg_vout_v", label="DC Voltage", min=None, typ=5.0, max=None, unit="V", conditions=None)
    assert ds.value_on_page(row, "")


def test_user_manual_satisfies_module_document_requirement(tmp_path: Path):
    led = Ledger(tmp_path)
    cid = led.propose(HUMAN, "component", part_number="5-8-LOGIC-EVM", role="Buffer adapter", category="module")
    led.append(HUMAN, "record.confirmed", id=cid)
    led.propose(HUMAN, "datasheet", component=cid, file="evm.pdf", doc="user_manual", part_match=True)
    st = docs.status(led, led.state(), led.state().records[cid])
    assert st["missing"] == []


def test_ask_service_routes_external_mcp_and_local_python():
    assert hq._ask_service("Restore the Autodesk Fusion MCP connection", "") == "External Service"
    assert hq._ask_service("Install numpy and opencv into project python venv", "") == "Internal Service"


def test_autotest_needs_lists_both_desktop_and_simulation(tmp_path: Path):
    led = Ledger(tmp_path)
    led.append(HUMAN, "project.created", name="Arm", aim="Track color", scope="Desk")
    led.append(HUMAN, "concept.approved", summary="Arm", decisions=[], open_questions=[])
    for g in ("G0", "G1", "G2"):
        led.append(HUMAN, "gate.approved", gate=g)
    for dev in ("desktop", "simulation"):
        folder = tmp_path / "firmware" / dev
        folder.mkdir(parents=True)
        (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    needs = [n["device"] for n in hq.needs(led) if n["kind"] == "autotest"]
    assert set(needs) == {"desktop", "simulation"}


def test_cadquery_build_cad_models_and_safety(tmp_path: Path):
    bad = geometry.build_cad_models(tmp_path, "import os\nparts = {}", {"M-01"})
    assert "not allowed" in bad["error"]

    script = """
import cadquery as cq
parts = {
    "M-01": cq.Workplane("XY").box(100, 80, 10),
    "M-02": cq.Workplane("XY").transformed(offset=(0, 0, 20)).box(40, 20, 20),
}
"""
    res = geometry.build_cad_models(tmp_path, script, {"M-01", "M-02"})
    assert res.get("ok") is True
    assert set(res["built"]) == {"M-01", "M-02"}
    assert res["built"]["M-01"]["valid"] is True
    assert (tmp_path / "mechanics" / "cad" / "M-01.step").is_file()
    assert (tmp_path / "mechanics" / "cad" / "assembly.stl").is_file()
    assert res["clashes"] == []


def test_to_buy_skips_mechanical_electrical_envelopes_when_electrical_confirmed(tmp_path: Path):
    from buildanything import designneeds as dn

    led = Ledger(tmp_path)
    c1 = led.propose(HUMAN, "component", part_number="FEETECH FS5106B", role="Pan servo", fills="Pan servo")
    c2 = led.propose(HUMAN, "component", part_number="MEAN WELL GST60A05-P1J", role="Servo DC supply", fills="Servo DC supply")
    led.append(HUMAN, "record.confirmed", id=c1)
    led.append(HUMAN, "record.confirmed", id=c2)
    parts = [
        {"fields": {"number": "M-02", "name": "Desk-edge clamp assemblies", "process": "Bought"}},
        {"fields": {"number": "M-08", "name": "Pan drive motor", "process": "Bought"}},
        {"fields": {"number": "M-15", "name": "Power interface or supply", "process": "Bought"}},
    ]
    bought = dn.to_buy(led.state(), parts)
    assert "FEETECH FS5106B" in bought and "MEAN WELL GST60A05-P1J" in bought
    assert "Desk-edge clamp assemblies" in bought
    assert "Pan drive motor" not in bought and "Power interface or supply" not in bought


def test_generated_ba_parts_header_is_marked_generated(tmp_path: Path):
    from buildanything import firmware

    led = Ledger(tmp_path)
    led.append(HUMAN, "project.created", name="Arm", aim="Track color", scope="Desk")
    inc = tmp_path / "firmware" / "aim-controller" / "include"
    inc.mkdir(parents=True)
    (inc / "ba_parts.h").write_text(f"/* {df.PARTS_MARK}. Do not edit. */\n#define BA_TEST 1\n", encoding="utf-8")
    scanned = firmware.scan_workspace(tmp_path, "aim-controller")
    assert scanned and scanned[0]["generated"] is True
    blockers = gatereport.blockers("G4", led.state(), led)
    assert not any("ba_parts.h" in text for _owner, text in blockers)


def test_enclosure_protoboard_and_smd_adapter_not_flagged_unconnected(tmp_path: Path):
    led = Ledger(tmp_path)
    led.append(HUMAN, "project.created", name="Arm", aim="Track color", scope="Desk")
    mcu = led.propose(HUMAN, "component", part_number="Arduino Nano Every", role="MCU")
    servo = led.propose(HUMAN, "component", part_number="FEETECH FS5106B", role="Pan servo")
    box = led.propose(HUMAN, "component", part_number="Hammond 1591XXESBK", role="Electrical enclosure")
    proto = led.propose(HUMAN, "component", part_number="Adafruit 1609 Perma-Proto Breadboard", role="Assembly board")
    evm = led.propose(HUMAN, "component", part_number="5-8-LOGIC-EVM", role="Buffer surface-mount adapter")
    for cid in (mcu, servo, box, proto, evm):
        led.append(HUMAN, "record.confirmed", id=cid)
    net = led.propose(HUMAN, "net", name="GND", kind="ground", nominal_v=0.0, members=[
        {"component": mcu, "pin": "GND", "role": "ground"},
        {"component": servo, "pin": "GND", "role": "ground"},
    ])
    led.append(HUMAN, "record.confirmed", id=net)
    blockers = gatereport.blockers("G4", led.state(), led)
    unconnected = [text for _owner, text in blockers if "Not connected to anything yet" in text]
    assert unconnected == []


def test_ac_neutral_at_zero_volts_not_flagged_outside_ac_operating_range(tmp_path: Path):
    from buildanything import compat

    led = Ledger(tmp_path)
    psu = led.propose(HUMAN, "component", part_number="MEAN WELL GST60A05-P1J", role="AC-DC supply")
    led.append(HUMAN, "record.confirmed", id=psu)
    p = led.propose(HUMAN, "parameter", component=psu, kind="op_supply_v", label="AC input", min=90.0, typ=None, max=264.0, unit="V")
    led.append(HUMAN, "record.confirmed", id=p)
    net_l = led.propose(HUMAN, "net", name="AC live", kind="power", nominal_v=120.0, members=[{"component": psu, "pin": "AC/L", "role": "power_in"}])
    net_n = led.propose(HUMAN, "net", name="AC neutral", kind="power", nominal_v=0.0, members=[{"component": psu, "pin": "AC/N", "role": "power_in"}])
    led.append(HUMAN, "record.confirmed", id=net_l)
    led.append(HUMAN, "record.confirmed", id=net_n)
    fails = [c for c in compat.run_checks(led.state()) if c["status"] == "fail" and c["rule"] == "Supply voltage"]
    assert fails == []






def test_to_buy_skips_battery_regulator_protection_and_wiring_envelopes(tmp_path: Path):
    from buildanything import designneeds as dn

    led = Ledger(tmp_path)
    for number, role in [("2S 350 mAh LiPo pack", "Battery"), ("MP1584EN buck module", "5 V regulator"), ("Littelfuse 0297005", "Battery input fuse"), ("XT30 connectors and 24 AWG cable", "Wiring")]:
        led.append(HUMAN, "record.confirmed", id=led.propose(HUMAN, "component", part_number=number, role=role, fills=role))
    names = ["2S 350 mAh LiPo", "6 V 5 A buck converter", "Protection and power distribution assembly", "Wiring and connectors", "Shin bracket"]
    bought = dn.to_buy(led.state(), [{"fields": {"number": f"M-{i}", "name": n, "process": "Bought"}} for i, n in enumerate(names)])
    assert [n for n in names if n in bought] == ["Shin bracket"]
