"""One small sample board per chip family, written the way real firmware for that family usually is, run on the bench.
Each new gap between real firmware and the bench (a missing header, a wrong signature) shows up here first."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from buildanything import bench

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")

SCENARIO = (
    '#include "fakes.h"\n#include <string>\nBENCH_SCENARIO("Answers ping", "R1") {\n  bench::run_ms(20);\n  bench::serial_send("p");\n'
    '  double ms = bench::run_until([&] { return bench::serial_output().find("pong") != std::string::npos; }, 200);\n'
    '  bench::check(ms >= 0, "pong after %.2f ms", ms);\n}\n'
)

BOARDS = {
    "avr": ("atmelavr", "uno", r'''
#include <Arduino.h>
#include <avr/pgmspace.h>
#include <EEPROM.h>
#include <Wire.h>
const char banner[] PROGMEM = "ready";
static uint8_t boots;
void setup() {
  Serial.begin(9600);
  boots = EEPROM.read(0); EEPROM.update(0, boots + 1);
  Wire.begin();
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.println(F("start"));
  char buf[8]; strcpy_P(buf, banner); Serial.println(buf);
}
void loop() {
  static unsigned long last = 0;
  if (millis() - last > 5) { last = millis(); digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN)); }
  if (Serial.available() && Serial.read() == 'p') Serial.println(F("pong"));
}
'''),
    "stm32": ("ststm32", "nucleo_f401re", r'''
#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
HardwareSerial Serial2(PA3, PA2);
void setup() {
  Serial.begin(115200);
  Serial2.begin(9600);
  Wire.setClock(400000); Wire.begin();
  SPI.begin();
  pinMode(PC13, INPUT_PULLUP);
  analogReadResolution(12);
  (void)analogRead(PA0);
}
void loop() {
  if (Serial.available() && Serial.read() == 'p') { Serial.print("pong"); Serial.println(); }
}
'''),
    "esp32": ("espressif32", "esp32dev", r'''
#include <Arduino.h>
#include <Preferences.h>
#include <Wire.h>
#include <esp_timer.h>
Preferences prefs;
static hw_timer_t* timer = nullptr;
static volatile uint32_t ticks = 0;
void IRAM_ATTR on_tick() { ticks++; }
void setup() {
  Serial.begin(115200);
  prefs.begin("app", false); uint32_t n = prefs.getUInt("boots", 0); prefs.putUInt("boots", n + 1); prefs.end();
  Wire.begin(21, 22);
  ledcAttach(2, 5000, 8); ledcWrite(2, 128);
  (void)esp_timer_get_time();
  timer = timerBegin(1000000);              // 1 MHz count
  timerAttachInterrupt(timer, &on_tick);
  timerAlarm(timer, 1000, true, 0);         // every 1 ms
}
void loop() {
  if (Serial.available() && Serial.read() == 'p' && ticks >= 5) Serial.printf("%s %u\n", "pong", (unsigned)ticks);  // only once the timer fires
  delay(1);
}
'''),
}


@pytest.mark.parametrize("family", sorted(BOARDS))
def test_a_typical_board_of_each_family_runs_on_the_bench(tmp_path: Path, family: str) -> None:
    platform, board, code = BOARDS[family]
    base = tmp_path / "firmware" / family
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "platformio.ini").write_text(f"[env:device]\nplatform = {platform}\nboard = {board}\nframework = arduino\n")
    (base / "src" / "main.cpp").write_text(code)
    folder = bench.bench_dir(tmp_path, family)
    (folder / "fakes").mkdir(parents=True)
    (folder / "fakes" / "none.h").write_text('#pragma once\n#include "bench.h"\n')
    (folder / "scenarios.cpp").write_text(SCENARIO)
    result = bench.run(tmp_path, family)
    assert result.get("stage") == "run" and result["scenarios"][0]["passed"], [e["text"] for e in result.get("errors", [])][:6] or result
