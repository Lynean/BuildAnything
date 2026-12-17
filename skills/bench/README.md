# BuildAnything Held-Out A/B Benchmark (`skills/bench/`)

Repeatable held-out benchmark comparing **Arm A (plain prompting, no skill)** vs **Arm B (same agent + `buildanything` skill)** across 4 diverse tasks:

| Task | Domain | Hidden Grader |
|---|---|---|
| `t1_bill_tracker` | Single-file phone web app (`index.html`) | `browse.mjs` real headless browser (Jan 31 → Feb 28 due dates, undo, delete, `// reopen` persistence, zero horizontal overflow) |
| `t2_usage_ledger` | Python CLI data tool (`ledger.py`) | Rolling 24h window, idempotent duplicate event IDs, malformed row handling, exit codes |
| `t3_thermal_watchdog` | Firmware/control state machine (`watchdog.py`) | ADC→mV/°C math, hysteresis, debounce, fault latch, cool-down reset, bounded ring log |
| `t4_sensor_enclosure` | 3D CAD enclosure (`enclosure.sculta`) | `cad_check.py` + `sculta`: watertight manifold, exact `40x28x14` mm envelope, single component, cavity volume bounds, `.stl`/`.png` exports |

## Usage

```powershell
# List tasks
python skills/bench/ab_eval.py --list

# Grade two existing output folders blindly against a task's hidden checks
python skills/bench/ab_eval.py --task t4_sensor_enclosure --grade-only path/to/arm_a path/to/arm_b

# Run automated A/B trial using a local CLI runner (codex, claude, or agy)
python skills/bench/ab_eval.py --task t2_usage_ledger --runner codex:gpt-6.1-terra
```

**Rule:** Never show `hidden_check.py` to either arm during a run. Only `REQUEST.md` is given to the builder.
