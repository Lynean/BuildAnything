"""The laptop bench's own rules, with a tiny hand-written firmware, fake and scenarios. No AI involved."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from buildanything import bench, ci

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")

FIRMWARE = r'''
#include <Arduino.h>
#include <SPI.h>
#include "ba_pins.h"
volatile int presses = 0;
void on_press() { presses++; }
void setup() {
  Serial.begin(115200);
  digitalWrite(BA_PIN_LIGHT, HIGH);   // a mistake: written before pinMode
  pinMode(BA_PIN_LIGHT, OUTPUT);
  pinMode(BA_PIN_BUTTON, INPUT);
  attachInterrupt(digitalPinToInterrupt(BA_PIN_BUTTON), on_press, FALLING);
  SPI.begin();
}
void loop() {
  static int seen = 0;
  if (presses != seen) { seen = presses; Serial.println("press"); }
  if (Serial.available()) { int c = Serial.read(); if (c == 'x') { SPI.beginTransaction(SPISettings(SLOW_HZ, MSBFIRST, SPI_MODE0)); for (int i = 0; i < 1000; ++i) SPI.transfer(0xAA); SPI.endTransaction(); Serial.println("sent"); } }
}
'''

FAKES = r'''
#pragma once
#include "bench.h"
#include "ba_pins.h"
class FakeButton : public bench::Device {
 public:
  FakeButton() : Device("Button") {}
  void press() { down_ = true; changed(BA_PIN_BUTTON); }
  void release() { down_ = false; changed(BA_PIN_BUTTON); }
  int drive(int pin) override { return pin == BA_PIN_BUTTON ? (down_ ? 0 : 1) : -1; }
 private:
  bool down_ = false;
};
inline FakeButton button;
class FakeLight : public bench::Device {
 public:
  FakeLight() : Device("Light") {}
  bool on() const { return bench::level(BA_PIN_LIGHT) == 1; }
};
inline FakeLight light;
class FakeBus : public bench::Device {
 public:
  FakeBus() : Device("Bus") {}
  uint8_t on_spi(uint8_t out, const bench::SpiState& s) override { if (s.hz > 10000000) problem("SPI at %u Hz, above 10 MHz", (unsigned)s.hz); ++bytes; return 0xFF; }
  long bytes = 0;
};
inline FakeBus bus;
'''

SCENARIOS = r'''
#include "fakes.h"
#include <string>
BENCH_SCENARIO("The light is on after start-up", "R1") {
  bench::run_ms(10);
  bench::check(light.on(), "light on");
}
BENCH_SCENARIO("A press is reported within 5 ms", "R2") {
  bench::run_ms(10);
  size_t before = bench::serial_output().size();
  button.press();
  double ms = bench::run_until([&] { return bench::serial_output().find("press", before) != std::string::npos; }, 50);
  bench::measure("press to report", ms, "ms");
  bench::check(ms >= 0 && ms <= 5, "reported after %.2f ms", ms);
}
BENCH_SCENARIO("1000 SPI bytes take the time the clock says", "R3") {
  bench::run_ms(10);
  bench::serial_send("x");
  double t0 = bench::now_ms();
  double ms = bench::run_until([&] { return bench::serial_output().find("sent") != std::string::npos; }, 1000);
  bench::measure("send time", ms, "ms");
  bench::check(bus.bytes == 1000, "bytes %ld", bus.bytes);
  bench::check(ms > 1.5, "1000 bytes at 5.25 MHz took %.2f ms", ms);
  (void)t0;
}
'''


def _project(tmp_path: Path, slow_hz: int) -> Path:
    base = tmp_path / "firmware" / "board"
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "platformio.ini").write_text("[env:device]\nplatform = ststm32\nboard = nucleo_f401re\nframework = arduino\n")
    (base / "include" / "ba_pins.h").write_text("#define BA_PIN_LIGHT PB10\n#define BA_PIN_BUTTON PC13\n")
    (base / "src" / "main.cpp").write_text(FIRMWARE.replace("SLOW_HZ", str(slow_hz)))
    folder = bench.bench_dir(tmp_path, "board")
    (folder / "fakes").mkdir(parents=True)
    (folder / "fakes" / "parts.h").write_text(FAKES)
    (folder / "scenarios.cpp").write_text(SCENARIOS)
    return tmp_path


def test_bench_runs_real_firmware_against_fakes(tmp_path: Path) -> None:
    root = _project(tmp_path, 6000000)
    result = bench.run(root, "board")
    assert result["ran"] and result["stage"] == "run", result
    by = {s["covers"]: s for s in result["scenarios"]}
    # A write before pinMode is lost on STM32, so the light stays off, and the bench says why.
    assert not by["R1"]["passed"]
    assert any("written before pinMode" in p["text"] for p in by["R1"]["problems"])
    # Interrupts fire on the fake's press, and the report comes back over the laptop link.
    assert by["R2"]["checks"][-1]["ok"], by["R2"]
    # 6 MHz asked becomes 5.25 MHz on the wire (84 MHz / 16), and 1000 bytes take at least 8000 bits of time.
    send = next(m for m in by["R3"]["measures"] if m["name"] == "send time")["value"]
    assert send > 1.5 and all(c["ok"] for c in by["R3"]["checks"]), by["R3"]


def test_a_fake_reports_a_broken_rule_and_ci_routes_it(tmp_path: Path) -> None:
    root = _project(tmp_path, 20000000)
    result = bench.run(root, "board")
    r3 = next(s for s in result["scenarios"] if s["covers"] == "R3")
    assert any("above 10 MHz" in p["text"] for p in r3["problems"])

    class FakeLedger:
        def __init__(self, root: Path) -> None:
            self.root = root
    ok, problems, owners, ran = ci.bench_verdict(FakeLedger(root), "board", result)  # type: ignore[arg-type]
    assert ran and not ok
    assert any("above 10 MHz" in p for p in problems)
    # No driver layer in this firmware, so Software owns every part of it.
    assert set(owners) == {"Software"}


def test_firmware_that_hangs_is_reported_not_waited_on_forever(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _project(tmp_path, 6000000)
    main = root / "firmware" / "board" / "src" / "main.cpp"
    main.write_text(main.read_text().replace("static int seen = 0;", "static int seen = 0; volatile int spin = 1; while (spin) {}"))
    monkeypatch.setattr(bench, "WALL_SECONDS", 5)
    result = bench.run(root, "board")
    first = result["scenarios"][0]
    assert "stopped responding" in first["error"] and not first["passed"]


def test_bench_failures_send_no_work_until_a_person_accepts_the_bench(tmp_path: Path) -> None:
    from buildanything.ledger import Actor, Ledger

    root = _project(tmp_path, 20000000)
    led = Ledger(root)
    led.append(Actor.human(), "project.created", name="Bench", aim="", scope="")
    result = bench.run(root, "board")
    ci.record(led, "Bench:board", bench.fingerprint(root, "board"), *ci.bench_verdict(led, "board", result))
    assert not any(stage.startswith("Bench") for _owner, stage in [(o, t.split(" ")[0]) for o, t in ci.tool_problems(led)])
    led.append(Actor.human(), "bench.accepted", device="board", version=bench.version(root, "board"))
    assert any("failed on the laptop" in text for _owner, text in ci.tool_problems(led))
    # Changing a fake makes it a new bench, which needs looking at again.
    fake = bench.bench_dir(root, "board") / "fakes" / "parts.h"
    fake.write_text(fake.read_text() + "\n// changed\n")
    assert not ci.bench_accepted(led, "board")


def test_a_person_can_turn_the_fake_screen_to_match_the_real_one(tmp_path: Path) -> None:
    root = _project(tmp_path, 6000000)
    bench.set_screen(root, "board", "rotate_180")
    assert "#define BENCH_SCREEN_TURN 1" in bench.board_header(root / "firmware" / "board")
    with pytest.raises(ValueError):
        bench.set_screen(root, "board", "sideways")


def test_esp32_native_usb_serial_is_the_laptop_link_on_the_bench(tmp_path: Path) -> None:
    base = tmp_path / "firmware" / "xiao"
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "platformio.ini").write_text("[env:device]\nplatform = espressif32\nboard = seeed_xiao_esp32s3\nframework = arduino\n")
    (base / "src" / "main.cpp").write_text(
        "#include <Arduino.h>\n#include <USB.h>\n#include <USBCDC.h>\n#include <esp32-hal-adc.h>\n#include <esp_timer.h>\nstatic USBCDC cdc(0);\n"
        "static volatile uint32_t mv; static volatile int64_t us;\n"
        "void setup() { cdc.begin(115200); USB.begin(); analogSetAttenuation(ADC_11db); mv = analogReadMilliVolts(1); us = esp_timer_get_time(); }\n"
        "void loop() { if (cdc.available() && cdc.read() == 'p' && cdc.availableForWrite() > 0) cdc.print(\"pong\"); }\n")
    folder = bench.bench_dir(tmp_path, "xiao")
    (folder / "fakes").mkdir(parents=True)
    (folder / "fakes" / "none.h").write_text('#pragma once\n#include "bench.h"\n')
    (folder / "scenarios.cpp").write_text(
        '#include "fakes.h"\n#include <string>\nBENCH_SCENARIO("Native USB answers", "R1") {\n  bench::run_ms(5);\n  bench::serial_send("p");\n'
        '  double ms = bench::run_until([&] { return bench::serial_output().find("pong") != std::string::npos; }, 100);\n  bench::check(ms >= 0, "pong after %.2f ms", ms);\n}\n')
    result = bench.run(tmp_path, "xiao")
    assert result["stage"] == "run" and result["scenarios"][0]["passed"], result


def test_the_engine_bench_action_runs_and_records_the_result(tmp_path: Path) -> None:
    import asyncio

    from buildanything.engine import BuildAnythingEngine
    from buildanything.ledger import Actor, Ledger

    root = _project(tmp_path / "proj", 6000000)
    Ledger(root).append(Actor.human("owner"), "project.created", name="Bench", aim="A", scope="S")
    eng = BuildAnythingEngine.__new__(BuildAnythingEngine)
    eng.ledger = lambda _pid: Ledger(root)  # type: ignore[method-assign]
    out = asyncio.run(eng.software_action("proj", "run_bench", {"device": "board"}, actor="cli"))
    assert out["bench"]["stage"] == "run"


def test_the_bench_leaves_out_files_the_host_test_list_marks_test_only(tmp_path):
    import json
    from buildanything import bench

    base = tmp_path / "firmware" / "dev"
    (base / "src").mkdir(parents=True)
    (base / "host_tests.json").write_text(json.dumps({"tests": [{"name": "t", "sources": ["src/*.cpp"], "exclude": ["*_test.cpp", "host_*.cpp"]}]}))
    assert bench._test_only(base) == ["*_test.cpp", "host_*.cpp"]
    (base / "host_tests.json").write_text("not json")
    assert bench._test_only(base) == []


def test_the_bench_keeps_real_firmware_files_a_test_swaps_for_fakes(tmp_path):
    from buildanything import bench

    src = tmp_path / "src"
    src.mkdir()
    (src / "battery.cpp").write_text("bool Battery_Read(unsigned *mv) { *mv = 7400; return true; }\n")
    (src / "host_battery_test.cpp").write_text("bool Battery_Read(unsigned *mv) { return false; }\nint main(void) { return 0; }\n")
    (src / "app.cpp").write_text("void setup() {}\n")
    patterns = ["host_*.cpp", "battery.cpp"]                  # the test excludes the real battery.cpp to use its own fake
    assert bench._is_test_program(src / "host_battery_test.cpp", patterns)
    assert not bench._is_test_program(src / "battery.cpp", patterns)   # real firmware: the bench needs it
    assert not bench._is_test_program(src / "app.cpp", patterns)


def test_freertos_tasks_run_on_the_bench_clock_alongside_loop(tmp_path: Path) -> None:
    base = tmp_path / "firmware" / "xiao"
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "platformio.ini").write_text("[env:device]\nplatform = espressif32\nboard = seeed_xiao_esp32s3\nframework = arduino\n")
    (base / "src" / "main.cpp").write_text(
        "#include <Arduino.h>\n#include <freertos/FreeRTOS.h>\n#include <freertos/task.h>\n"
        "volatile int ticks = 0, once = 0, loops = 0;\n"
        "static void ticker(void*) { for (;;) { ticks++; vTaskDelay(pdMS_TO_TICKS(10)); } }\n"
        "static void starter(void*) { delay(5); once++; vTaskDelete(NULL); once += 100; }\n"
        "void setup() { xTaskCreate(ticker, \"tick\", 2048, NULL, 1, NULL); xTaskCreatePinnedToCore(starter, \"start\", 2048, NULL, 1, NULL, 1); }\n"
        "void loop() { loops++; }\n")
    folder = bench.bench_dir(tmp_path, "xiao")
    (folder / "fakes").mkdir(parents=True)
    (folder / "fakes" / "none.h").write_text('#pragma once\n#include "bench.h"\n')
    (folder / "scenarios.cpp").write_text(
        '#include "fakes.h"\nextern volatile int ticks, once, loops;\nBENCH_SCENARIO("Tasks share the bench", "R1") {\n  bench::run_ms(100);\n'
        '  bench::check(ticks >= 10 && ticks <= 11, "ticker ran %d times in 100 ms", ticks);\n  bench::check(once == 1, "one-shot task ran %d", once);\n'
        '  bench::check(loops > 1000, "loop ran %d times", loops);\n}\n')
    result = bench.run(tmp_path, "xiao")
    assert result["stage"] == "run" and result["scenarios"][0]["passed"], result


def test_build_bench_rewrites_a_named_wrong_fake_and_keeps_the_rest(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    from buildanything import benchwriter, ci
    from buildanything.ledger import Ledger

    parts = [{"component": {"id": "com_imu", "fields": {"part_number": "Adafruit 4754 BNO085"}}, "built_in": False, "connections": []},
             {"component": {"id": "com_res", "fields": {"part_number": "Vishay 10K"}}, "built_in": False, "connections": []}]
    calls: list[tuple[str, str]] = []

    async def fake_write(_l, _g, _r, _d, part, correction=""):
        calls.append((part["component"]["id"], correction))
        return {"part_number": part["component"]["fields"]["part_number"]}

    async def scenarios(*_a):
        return {"not_covered": []}

    monkeypatch.setattr(benchwriter, "parts_for", lambda *_a: parts)
    monkeypatch.setattr(benchwriter, "fakes", lambda *_a: [{"component": "com_imu", "file": "imu.h"}, {"component": "com_res", "file": "res.h"}])
    monkeypatch.setattr(benchwriter, "write_fake", fake_write)
    monkeypatch.setattr(benchwriter, "write_scenarios", scenarios)
    monkeypatch.setattr(benchwriter.bench, "run", lambda *_a: {"ran": True, "scenarios": []})
    monkeypatch.setattr(benchwriter.bench, "fingerprint", lambda *_a: "fp")
    monkeypatch.setattr(ci, "record", lambda *_a, **_k: None)
    led = Ledger(tmp_path)
    run = lambda **kw: asyncio.run(benchwriter.build_bench(led, None, tmp_path, "board", **kw))  # type: ignore[arg-type]

    run()
    assert calls == []  # both fakes exist: nothing rewritten
    run(rewrite="adafruit 4754  bno085", why="Sends the channel-0 advertisement after reset.")
    assert calls == [("com_imu", "Sends the channel-0 advertisement after reset.")]
    assert "No part called" in run(rewrite="Nope", why="x")["error"]
    assert "Say why" in run(rewrite="Vishay 10K")["error"]


def test_a_failed_scenario_rewrite_keeps_the_previous_scenarios(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from buildanything import benchwriter
    from buildanything.ledger import Ledger

    target = bench.bench_dir(tmp_path, "board") / "scenarios.cpp"
    target.parent.mkdir(parents=True)
    target.write_text("BENCH_SCENARIO(old)")

    class Bad:
        async def run(self, **_k):
            return SimpleNamespace(code="no scenarios here", covered=[], not_covered=[])

    monkeypatch.setattr(benchwriter, "fakes", lambda *_a: [])
    out = asyncio.run(benchwriter.write_scenarios(Ledger(tmp_path), Bad(), tmp_path, "board"))  # type: ignore[arg-type]
    assert "previous scenarios were kept" in out["error"]
    assert target.read_text() == "BENCH_SCENARIO(old)"


def test_bench_results_show_the_first_i2c_transfers(tmp_path: Path) -> None:
    base = tmp_path / "firmware" / "xiao"
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "platformio.ini").write_text("[env:device]\nplatform = espressif32\nboard = seeed_xiao_esp32s3\nframework = arduino\n")
    (base / "src" / "main.cpp").write_text(
        "#include <Arduino.h>\n#include <Wire.h>\n"
        "void setup() { Wire.begin(); Wire.beginTransmission(0x4A); Wire.write((uint8_t)5); Wire.endTransmission(); Wire.requestFrom(0x4A, 4); }\nvoid loop() {}\n")
    folder = bench.bench_dir(tmp_path, "xiao")
    (folder / "fakes").mkdir(parents=True)
    (folder / "fakes" / "none.h").write_text('#pragma once\n#include "bench.h"\n')
    (folder / "scenarios.cpp").write_text('#include "fakes.h"\nBENCH_SCENARIO("Bus", "R1") {\n  bench::run_ms(1);\n  bench::check(false, "always fails");\n}\n')
    result = bench.run(tmp_path, "xiao")
    bus = result["scenarios"][0]["bus"]
    assert "I2C write 0x4A 1 bytes [05] no device acked" in bus[0] and "I2C read 0x4A 0 bytes no device answered" in bus[1], bus


def test_a_fake_rewrite_carries_every_earlier_correction(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from buildanything import benchwriter
    from buildanything.ledger import Actor, Ledger

    led = Ledger(tmp_path)
    led.append(Actor.system('bench'), "bench.fake_written", device="board", component="com_imu", file="imu.h", rules=1, gaps=[], corrected="Send reset-complete on channel 1.")
    seen: list[str] = []

    class Writer:
        async def run(self, **kw):
            seen.append(kw["values"]["feedback"])
            raise RuntimeError("stop here")

    for name in ("_facts", "_limits", "pages_for"):
        monkeypatch.setattr(benchwriter, name, lambda *_a: "")
    monkeypatch.setattr(benchwriter, "write_parts_header", lambda *_a: None)
    monkeypatch.setattr(benchwriter, "fakes", lambda *_a: [])
    part = {"component": {"id": "com_imu", "fields": {"part_number": "BNO085", "role": "IMU"}}, "built_in": False, "connections": []}
    with pytest.raises(RuntimeError):
        asyncio.run(benchwriter.write_fake(led, Writer(), tmp_path, "board", part, "Send the Initialize Response on channel 2."))  # type: ignore[arg-type]
    assert "Initialize Response on channel 2" in seen[0] and "Still true from an earlier correction: Send reset-complete on channel 1." in seen[0]
