# Request: Battery & Thermal Watchdog State Machine (`watchdog.py`)

Build a standalone Python 3.11+ module `watchdog.py` (standard library only) implementing a deterministic safety watchdog for a 1S LiPo + microcontroller board.

## Required API
Provide class `ThermalWatchdog(debounce_samples: int = 3, max_log: int = 16)`:
- `adc_to_mv(adc: int) -> float`: 12-bit ADC (`0..4095`), `Vref = 3300 mV`, 1:2 voltage divider (`v_batt = (adc / 4095) * 3300 * 2`). Clamp invalid ADC outside `0..4095` by raising `ValueError`.
- `step(battery_mv: float, temp_c: float) -> dict`:
  - **Fault thresholds:**
    - `UNDER_VOLTAGE`: `battery_mv < 3300.0` (recovers only when `battery_mv >= 3450.0`)
    - `OVER_TEMP`: `temp_c >= 70.0` (recovers only when `temp_c <= 60.0`)
  - **Debounce:** A fault condition must be present for `debounce_samples` **consecutive** `step()` calls before transitioning `state` from `"OK"` to `"FAULT"`. A single glitch below `debounce_samples` resets the counter and does NOT trip `"FAULT"`.
  - **Fault Latch:** Once `state == "FAULT"`, `state` MUST stay `"FAULT"` even after readings return to safe levels, until `reset()` is explicitly called.
  - **Bounded ring log:** Record every state transition / fault event in `self.log` (list of dicts) capped at `max_log` newest entries.
  - Returns `{"state": "OK" | "FAULT", "active_faults": list[str], "output_enabled": bool}` where `output_enabled` is `True` only when `state == "OK"`.
- `reset(battery_mv: float, temp_c: float) -> bool`:
  - Clears `"FAULT"` back to `"OK"` **only if** readings satisfy the **recovery hysteresis** (`battery_mv >= 3450.0` AND `temp_c <= 60.0`). Returns `True` if cleared, `False` if refused (staying `"FAULT"`).
