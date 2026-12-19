# Day-2 Bring-Up & Failure Forensics

Use this reference when bringing up new physical hardware on the bench or diagnosing a real failure in hardware, firmware, or software. Never guess a root cause from code alone — measure and reproduce first.

## Hardware Bench Bring-Up (In Strict Order)
Stop before energizing hardware unless the user authorized it.

1. **Visual & Continuity Check (Power OFF):**
   - Inspect under magnification for solder bridges, tombstoned passives, reversed diodes/LEDs/polarized caps, and IC pin-1 orientation.
   - Measure resistance to `GND` on `VBUS`, `VBAT`, and every regulated rail (`VDD`). A near-short (`< 10 Ω` on a low-power logic rail) stops bring-up immediately.
2. **Current-Limited First Power-Up:**
   - Power from a bench supply with current limit set to `~1.5×` expected idle draw (e.g., `20–50 mA` for a wearable/MCU board) **before** connecting a LiPo cell.
   - Verify no component heats up and measure each regulator output (`VDD`) against its datasheet tolerance.
3. **Debug / Programming Interface:**
   - Confirm SWD/JTAG/USB-UART enumerates and reads the MCU device ID cleanly before flashing application firmware.
4. **Bus & Peripheral Sanity (One Subsystem at a Time):**
   - Run an I2C/SPI bus scan; confirm every expected address ACKs and every `WHO_AM_I` register matches its datasheet value.
   - Verify interrupts, charging current/termination, and sleep current individually before running the full application loop.

## Evidence-First Bug Fix & Forensics Loop
1. **Reproduce on the real surface:** Capture exact failing inputs, measurements, logs, or oscilloscope/logic traces. Record the failing command or bench setup.
2. **List 2–3 competing hypotheses:** Do not anchor on the first guess.
3. **Eliminate by measurement:** Instrument or probe to rule hypotheses out until one surviving mechanism is proven.
4. **Apply the smallest root-cause fix:** Fix the first wrong decision, not the symptom.
5. **Prove fail → pass:** Re-run the exact original reproduction and confirm it now passes.
6. **Encode permanently:** Add a unit test, HAL mock test, or checker rule (`verify_design.py`, `pcb_check.py`, `fw_check.py`) that fails if this bug ever returns.
