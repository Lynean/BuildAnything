"""Firmware host tests run from the department's host_tests.json: built with g++, run, and recorded."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from buildanything import bench, hosttests
from buildanything.ledger import Actor, Ledger

pytestmark = pytest.mark.skipif(bench.compiler() is None, reason="needs g++")


def _board(root: Path) -> Path:
    base = root / "firmware" / "board"
    (base / "src").mkdir(parents=True)
    (base / "include").mkdir()
    (base / "include" / "add.h").write_text("int add(int a, int b);\n")
    (base / "src" / "add.cpp").write_text('#include "add.h"\nint add(int a, int b) { return a + b; }\n')
    (base / "src" / "add_test.cpp").write_text(
        '#include "add.h"\n#include <cstdio>\n#include <cstring>\n'
        'int main(int c, char** v) {\n#ifdef WANT_FIVE\n if (add(2, 3) != 5) return 1;\n#endif\n'
        ' if (c > 1 && std::strcmp(v[1], "bad") == 0) { std::puts("expected 6"); return 2; }\n std::puts("ok"); return 0; }\n')
    (base / "src" / "broken_test.cpp").write_text("int main() { return undefined_thing; }\n")
    (base / "host_tests.json").write_text(json.dumps({"include": ["include"], "tests": [
        {"name": "adds", "sources": ["src/*.cpp"], "exclude": ["broken_test.cpp"], "defines": ["WANT_FIVE"]},
        {"name": "fails", "sources": ["src/add*.cpp", "src/add_test.cpp"], "exclude": ["*_test.cpp"], "args": ["bad"]},
        {"name": "broken", "sources": ["src/broken_test.cpp"]},
        {"name": "escapes", "sources": ["../../outside.cpp"]},
    ]}))
    return base


def test_each_listed_test_builds_runs_and_reports_where_it_failed(tmp_path: Path) -> None:
    led = Ledger(tmp_path)
    led.append(Actor.human("owner"), "project.created", name="P", aim="A", scope="S")
    _board(tmp_path)
    res = hosttests.run(tmp_path, "board")
    by = {r["name"]: r for r in res["results"]}
    assert by["adds"]["ok"] and not by["fails"]["ok"] and "expected 6" in by["fails"]["output"]
    assert by["broken"]["stage"] == "build" and by["escapes"]["stage"] == "list"
    assert res["passed"] == 1 and res["failed"] == 3 and not res["ok"]
    hosttests.record(led, "board", res)
    ci = [e for e in led.events() if e["kind"] == "ci.result"][-1]["data"]
    assert ci["stage"] == "HostTests:board" and ci["ok"] is False and len(ci["problems"]) == 3
    assert hosttests.run(tmp_path, "board", only="adds")["ok"]


def test_a_missing_list_says_how_to_make_one(tmp_path: Path) -> None:
    (tmp_path / "firmware" / "board").mkdir(parents=True)
    with pytest.raises(hosttests.HostTestError, match="host_tests.json"):
        hosttests.run(tmp_path, "board")


def test_a_file_the_test_list_only_left_out_is_added_and_recorded(tmp_path: Path) -> None:
    """Fourteen duck tests failed to link on 2026-12-07 because their list lacked one file; two departments traded the fix
    for rounds. A file a test excludes on purpose (its fake goes in its place), or one with its own main(), is never added."""
    led = Ledger(tmp_path)
    base = tmp_path / "firmware" / "board"
    (base / "src" / "driver").mkdir(parents=True)
    (base / "src" / "driver" / "imu.cpp").write_text("unsigned imu_generation();\nunsigned imu_read() { return imu_generation() + 1; }\n")
    (base / "src" / "driver" / "imu_native.cpp").write_text("unsigned imu_generation() { return 41; }\n")
    (base / "src" / "driver" / "battery.cpp").write_text("int battery_mv() { return 7400; }\n")
    (base / "src" / "driver" / "other_test.cpp").write_text("unsigned imu_generation() { return 0; }\nint main() { return 0; }\n")
    (base / "src" / "imu_test.cpp").write_text("unsigned imu_read();\nint battery_mv();\nint main() { return imu_read() == 42 && battery_mv() == 1 ? 0 : 1; }\n")
    (base / "src" / "battery_fake_test.cpp").write_text("int battery_mv() { return 1; }\n")
    (base / "host_tests.json").write_text(json.dumps({"tests": [
        {"name": "imu", "sources": ["src/imu_test.cpp", "src/driver/imu.cpp", "src/battery_fake_test.cpp"], "exclude": ["battery.cpp"]},
        {"name": "nothing_to_find", "sources": ["src/driver/imu.cpp"]},
    ]}))
    res = hosttests.run(tmp_path, "board")
    by = {r["name"]: r for r in res["results"]}
    assert by["imu"]["ok"], by["imu"]
    assert res["repaired"] == {"imu": ["src/driver/imu_native.cpp"]}           # not battery.cpp (excluded), not other_test.cpp (main)
    saved = json.loads((base / "host_tests.json").read_text())
    assert saved["tests"][0]["sources"][-1] == "src/driver/imu_native.cpp" and "added" in res["summary"].lower()
    assert not by["nothing_to_find"]["ok"] and by["nothing_to_find"]["stage"] == "build"   # no main anywhere it may use: still fails
    hosttests.record(led, "board", res)
    assert [e["data"]["added"] for e in led.events() if e["kind"] == "firmware.host_tests_repaired"] == [{"imu": ["src/driver/imu_native.cpp"]}]
    assert hosttests.run(tmp_path, "board").get("repaired") is None            # the saved list needs no repair the next time
