"""Private hidden grader for t3_thermal_watchdog."""
import importlib.util
from pathlib import Path


def grade(work_dir: Path) -> dict:
    mod_path = work_dir / "watchdog.py"
    if not mod_path.is_file():
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "watchdog.py exists", "ok": False, "msg": "watchdog.py not found"}]}

    spec = importlib.util.spec_from_file_location("watchdog_under_test", mod_path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "import watchdog.py", "ok": False, "msg": str(exc)}]}

    checks = []
    wd = mod.ThermalWatchdog(debounce_samples=3, max_log=4)

    # 1. ADC conversion & out-of-range check
    try:
        mv = wd.adc_to_mv(4095)
        ok_adc = abs(mv - 6600.0) < 1e-3
        raised = False
        try:
            wd.adc_to_mv(4096)
        except ValueError:
            raised = True
        checks.append({"name": "adc_to_mv formula + bounds", "ok": ok_adc and raised, "msg": f"mv={mv}, raised={raised}"})
    except Exception as exc:
        checks.append({"name": "adc_to_mv formula + bounds", "ok": False, "msg": str(exc)})

    # 2. Debounce: 2 hot samples + 1 cool sample must NOT trip
    wd.step(3800.0, 75.0)
    wd.step(3800.0, 75.0)
    r_ok = wd.step(3800.0, 40.0)
    checks.append({"name": "debounce ignores 2-sample glitch", "ok": r_ok["state"] == "OK" and r_ok["output_enabled"] is True, "msg": str(r_ok)})

    # 3. 3 consecutive hot samples trip FAULT and latch even when cool
    wd.step(3800.0, 72.0)
    wd.step(3800.0, 72.0)
    r_trip = wd.step(3800.0, 72.0)
    r_latch = wd.step(3900.0, 35.0)
    checks.append({"name": "3 consecutive samples trip and latch FAULT", "ok": r_trip["state"] == "FAULT" and r_latch["state"] == "FAULT" and r_latch["output_enabled"] is False, "msg": f"trip={r_trip}, latch={r_latch}"})

    # 4. Hysteresis on reset: 65C (below 70C trip, above 60C recovery) must REFUSE reset
    refused = wd.reset(3900.0, 65.0)
    accepted = wd.reset(3900.0, 58.0)
    r_after = wd.step(3900.0, 58.0)
    checks.append({"name": "reset enforces recovery hysteresis", "ok": (refused is False) and (accepted is True) and r_after["state"] == "OK", "msg": f"refused={refused}, accepted={accepted}, after={r_after}"})

    # 5. Ring log bounded to max_log=4
    for _ in range(6):
        wd.step(3100.0, 40.0); wd.step(3100.0, 40.0); wd.step(3100.0, 40.0)
        wd.reset(3800.0, 40.0)
    checks.append({"name": "ring log bounded to max_log", "ok": len(wd.log) <= 4, "msg": f"len(log)={len(wd.log)}"})

    passed = sum(1 for c in checks if c["ok"])
    return {"ok": passed == len(checks), "passed": passed, "total": len(checks), "checks": checks}
