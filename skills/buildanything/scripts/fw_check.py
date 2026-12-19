"""Deterministic firmware HAL-boundary, host-test, and flash-budget checker.

Enforces pstack's firmware HAL discipline:
  1. Core logic files (--core-dir) must NOT directly include/import MCU vendor SDKs
     or hardware bus drivers (nrf.h, stm32*.h, esp_*.h, Arduino.h, machine, rp2, etc.)
     so algorithms and state machines stay 100% host-testable and simulatable.
  2. Optional host test command (--test-cmd) must run and exit 0.
  3. Optional firmware binary (--bin) must fit within --max-bytes.

Usage:
    python fw_check.py --core-dir firmware/core [--extra-forbidden my_sdk.h] \
        [--bin build/app.bin --max-bytes 262144] [-- python -m unittest]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_FORBIDDEN_C_HEADERS = (
    r"nrf\w*\.h",
    r"nrfx_\w+\.h",
    r"stm32\w*\.h",
    r"esp_\w+\.h",
    r"driver/(?:i2c|spi|gpio|uart|adc|ledc|twai)\.h",
    r"hardware/(?:i2c|spi|gpio|uart|adc|pwm|irq)\.h",
    r"pico/\w+\.h",
    r"zephyr/(?:drivers|device|kernel)\.h",
    r"Arduino\.h",
    r"Wire\.h",
    r"SPI\.h",
    r"avr/\w+\.h",
)

DEFAULT_FORBIDDEN_PY_MODULES = (
    "machine",
    "rp2",
    "utime",
    "uasyncio",
    "board",
    "busio",
    "digitalio",
    "RPi",
    "smbus",
    "smbus2",
    "spidev",
)

C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^">]+)[">]')
PY_IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import|import\s+([A-Za-z0-9_.,\s]+))")
RUST_USE_RE = re.compile(
    r"^\s*use\s+(nrf\w*|stm32\w*|esp_hal|esp_idf_\w*|rp_pico|rp2040_hal|embassy_\w+|cortex_m)\b"
)


def check_hal_boundary(core_dir: Path, extra_forbidden: list[str] | None = None) -> list[str]:
    if not core_dir.is_dir():
        return [f"Core directory not found: {core_dir}"]

    c_pats = [re.compile(rf"^{p}$") for p in DEFAULT_FORBIDDEN_C_HEADERS]
    py_mods = set(DEFAULT_FORBIDDEN_PY_MODULES)
    for item in (extra_forbidden or []):
        if item.endswith(".h"):
            c_pats.append(re.compile(rf"^{re.escape(item)}$"))
        else:
            py_mods.add(item)

    violations: list[str] = []
    source_files = [
        p for p in sorted(core_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in {".c", ".h", ".cc", ".cpp", ".hpp", ".py", ".rs"}
    ]
    if not source_files:
        return [f"No firmware source files found in {core_dir}"]

    for sf in source_files:
        rel = sf.relative_to(core_dir).as_posix()
        lines = sf.read_text(encoding="utf-8", errors="ignore").splitlines()
        ext = sf.suffix.lower()
        for lineno, line in enumerate(lines, 1):
            if ext in {".c", ".h", ".cc", ".cpp", ".hpp"}:
                m = C_INCLUDE_RE.match(line)
                if m:
                    hdr = m.group(1).strip().replace("\\", "/")
                    hdr_base = hdr.rsplit("/", 1)[-1]
                    if any(pat.match(hdr) or pat.match(hdr_base) for pat in c_pats):
                        violations.append(
                            f"{rel}:{lineno}: HAL violation — core logic includes hardware header '{hdr}'"
                        )
            elif ext == ".py":
                m = PY_IMPORT_RE.match(line)
                if m:
                    mods = [m.group(1)] if m.group(1) else [x.strip().split()[0] for x in m.group(2).split(",")]
                    for mod in mods:
                        root_mod = mod.split(".")[0]
                        if root_mod in py_mods:
                            violations.append(
                                f"{rel}:{lineno}: HAL violation — core logic imports hardware module '{root_mod}'"
                            )
            elif ext == ".rs":
                m = RUST_USE_RE.match(line)
                if m:
                    violations.append(
                        f"{rel}:{lineno}: HAL violation — core logic imports hardware crate '{m.group(1)}'"
                    )
    return violations


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check firmware HAL boundary, host tests, and optional binary size.")
    ap.add_argument("--core-dir", type=Path, required=True, help="Directory containing hardware-independent core logic")
    ap.add_argument("--extra-forbidden", nargs="*", default=[], help="Additional forbidden headers/modules")
    ap.add_argument("--bin", type=Path, default=None, dest="bin_path", help="Optional compiled firmware binary (.bin/.hex/.elf)")
    ap.add_argument("--max-bytes", type=int, default=None, help="Maximum allowed binary size in bytes")
    ap.add_argument("test_cmd", nargs=argparse.REMAINDER, help="Optional host test command (prefix with --)")
    args = ap.parse_args(argv)

    errors = check_hal_boundary(args.core_dir, extra_forbidden=args.extra_forbidden)

    if args.bin_path is not None:
        if not args.bin_path.is_file():
            errors.append(f"Firmware binary not found: {args.bin_path}")
        else:
            sz = args.bin_path.stat().st_size
            if sz == 0:
                errors.append(f"Firmware binary is empty (0 bytes): {args.bin_path}")
            elif args.max_bytes is not None and sz > args.max_bytes:
                errors.append(f"Firmware binary {args.bin_path.name} is {sz} B > limit {args.max_bytes} B")

    cmd = list(args.test_cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if cmd:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            errors.append(f"Host test command failed (exit={proc.returncode}): {tail}")

    if errors:
        print(f"FAIL: {len(errors)} firmware check issue(s):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"PASS: Firmware core HAL boundary clean in {args.core_dir}" + (" and host tests passed." if cmd else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
