# Engineering guidance

Read only the sections relevant to the project. Apply the user's existing standards and constraints first.

## Evidence and project memory

Maintain a small requirements table where useful: ID, measurable behavior, source (user or assumption), verification method, artifact/result, status. Distinguish planned, implemented, checked statically, simulated, bench-tested, and proven on the physical device. An incomplete requirement does not become proven because another test passed.

Record decisions with their reason and consequences. Keep unknowns explicit: unverified component availability, estimated costs, guessed dimensions, placeholder pins, and absent hardware logs. For a proposal, present a validation plan rather than claiming future tests have run.

`.buildanything/project.json` holds the standalone project's aim, scope, profile, pause flag, and directives. The helper reports it verbatim. The host maintains the plan and requirement evidence in the project's normal documents. `.buildanything/events.jsonl` records decisions and execution evidence; it is a local activity log, not the legacy app's hash-chained ledger. Do not copy one over the other. It provides no adversarial tamper resistance or concurrent-writer guarantees.

## Mechanical

Track units, coordinate frame, mounting interfaces, clearances, tolerances, materials, manufacturing process, and mass assumptions. Inspect geometry using CAD-native checks when available. Save editable source and appropriate STEP/STL/DXF exports. Visually inspect exports when tooling permits and report if this was unavailable. A clean interference report does not establish manufacturability or strength.

For Fusion MCP: `run_script` uses `read_only` in snake_case. Never call `adsk.doEvents()` inside bridge scripts; it can hang the handler. Include `def run(context): pass` when required by its wrapper. Save exports under the project, normally `mechanics/cad/`.

For headless 3D CAD with Sculta (`sculta-3d`, zero GPU, millisecond exports): author parametric `.sculta` scripts and verify them with `python <skill>/scripts/cad_check.py part.sculta --unit mm --out part.stl --render preview.png --draw blueprint.svg --expect-size WxDxH --max-components 1`. It enforces watertight manifold geometry, checks bounding-box dimensions and volumes, and exits 2 ("Not checked") if `sculta` is missing. Visually inspect the rendered PNG and SVG blueprint before claiming fit.

## Electrical and PCB

**Enforced PDF Datasheet, Pinout & ERC/DRC Gate:** Before claiming any PCB design is fab-ready, download the actual manufacturer PDF datasheet into `datasheets/<MPN>.pdf` for every active IC, RF module, sensor, and regulator in `bom.json` (use a `"datasheets": [...]` list when a part also needs a companion integration manual or app note), verify every symbol pin number/function and PCB footprint (pad count, pitch, pad size, exposed pad, RF/optical keepout) directly against the PDF, and run:
`python "<skill>/scripts/pcb_check.py" --bom bom.json --datasheets datasheets/ --kicad-dir kicad/ --doc-index DOCS_INDEX.md`
It verifies real readable `%PDF-` files (rejecting missing, empty, HTML bot-block, or garbled/unreadable PDFs), enforces schematic/PCB pin-count parity against `bom.json`, blocks disabled critical ERC rules or exclusions in `.kicad_pro`, and runs native `kicad-cli` ERC and DRC (`--schematic-parity`). Pass the generated `DOCS_INDEX.md` alongside `PLAN.md` and `bom.json` into `outside.py nitpick` so the outside expert audits whether the downloaded docs cover every domain-specific requirement (RF keepouts, thermal derating, battery PCM envelope, register maps) with zero extra agent calls. Exit `1` blocks fab-readiness until fixed; exit `2` (`Not checked`) must be reported explicitly as **unverified / NOT fab-ready**. If a PDF is blocked by a login, paywall, or bot-check, do not halt the rest of the build — keep going, mark that part **unverified / NOT fab-ready**, and at the end give the person one batched list of exact filenames to drop into `datasheets/<MPN>.pdf` (or open-datasheet substitutes).

Confirm exact part variants and operating limits (voltage domains, peak/continuous current, startup/inrush, strap states, pull-ups, decoupling, protections, thermal/battery limits, and connector polarity) directly from the downloaded PDFs — never infer pin compatibility from a connector shape or board family. When using the legacy electrical ledger, valid pin roles are `power_in`, `power_out`, `gnd`, `input`, `output`, `io`, and `pullup`, and I2C nets require explicit pull-up resistors to the right rail.

For the Altium AD25 bridge, inspect the live environment before scripting and keep Altium open without a blocking modal. DelphiScript helpers must be top-level; avoid nested procedures and `RaiseException`. Write diagnostic results to files. Schematic wires use `SetState_VerticesCount(2)` and 1-based `SetState_Vertex`. If building a Windows scripting launcher, Altium's scripting command requires a raw command string so quoted `ProjectName`/`ProcName` fields reach `CreateProcessW` intact.

## Firmware and software

Use agreed pins, hardware facts, and packet definitions as the source of truth. Never type GPIO numbers, I2C/SPI addresses, or register bitmasks from memory: cross-check board pin definitions against the schematic/netlist and verify register addresses, bitmasks, and timing directly against the downloaded PDFs in `datasheets/`.

Keep core logic (DSP, sensor fusion, gesture/control state machines, packet parsers, safety interlocks) behind a thin Hardware Abstraction Layer (HAL) so it compiles and runs on the host under unit tests and `engine.py mistakes` (planted faults). Always run the actual target compiler (`arm-none-eabi-gcc`, `arduino-cli`, `pio`, `west`, `mpy-cross`, etc.) when installed; if the target toolchain is absent, report **not compiled for target** explicitly. Enforce non-blocking bus timeouts and a defined fail-safe boot/recovery state so a missing or wedged sensor cannot hang the MCU.

Keep safety state and communications behavior explicit: an actuator lock need not suppress decoding, logging, and acknowledgements. Track timestamps, units, limits, calibration, and reconnect behavior.

Choose checks that establish observable requirements. Record build toolchain, commands, working directory, pass/fail, output artifacts, and untested targets. Compilation, fake hardware tests, and simulation each establish different things. Do not describe any as a successful flash or physical bring-up without evidence.

For this repository's Mission Control UI, preserve vanilla ES modules and neutral grey-black surfaces. No CSS gradients, glow shadows, or emojis. Canvas rendering must avoid `ctx.filter`; use prepared offscreen sprites when needed.

## Simulation (Testing & User Visualization)

Use simulation both as a **verification method** (before building, buying, or energizing hardware) and as a **user visualization tool** so the person can see and interact with how the design behaves.

- **Choose the smallest real simulator for the domain:**
  - *Sensors, DSP & firmware logic:* Drive the **actual** HAL-decoupled firmware/DSP code (not a separate toy rewrite) with synthetic sensor streams including noise, drift, dropouts, and threshold jitter from `CASES.md`.
  - *Circuits & power:* Run SPICE (`ngspice`) or equation-based transient checks (battery discharge, LDO dropout, charger termination, RC/filtering, thermal rise).
  - *Mechanics & motion:* Use `MuJoCo` (when installed) or kinematic/physics scripts built from the **actual exported CAD dimensions/geometry**.
  - *User visualization:* Provide an interactive browser sim (HTML/Canvas/WebGL verified with `browse.mjs`), multi-frame renders, or clear time-series plots showing inputs, internal mode transitions, and requirement threshold lines.
- **Keep simulation honest:** State model assumptions, initial conditions, noise/timestep settings, and what is *not* modeled. Compare outputs directly against measurable requirement thresholds, and verify with `engine.py mistakes` (planted faults) that a broken controller or out-of-spec parameter fails the sim.
- **Label evidence accurately:** Keep simulated runs and visual demos strictly separate from bench measurements and physical device proof.

## Procurement

Separate owned parts from purchases, per-unit cost from order cost, and confirmed stock/prices from estimates. Include quantity, supplier, date/currency, shipping/tax assumptions, alternatives, footprint/variant compatibility, and lead time when those affect the decision. Obtain current sources when needed. Producing a BOM is distinct from placing an order.

## Gate evidence for strict hardware projects

| Gate | Useful evidence |
| --- | --- |
| G0 Intake | Aim, scope, constraints, intended deliverables, known hazards |
| G1 Concept/research | Chosen concept, alternatives, grounded facts and unresolved assumptions |
| G2 Requirements/plan | Measurable requirements, tasks, verification methods, resolved serious review findings |
| G3 Interfaces | Agreed pin/power/mechanical/data contracts and affected consumers |
| G4 Design review | Design artifacts, compatibility checks, evidence coverage and remaining hardware assumptions |
| G5 Build/bring-up | Actual build/flash/assembly/power-on evidence within the user's authorization |
| G6 Integration/test | Requirement-by-requirement results on the intended device/environment |

The host evaluates evidence and follows the project's approval policy. A helper log entry alone does not approve a gate. Avoid scheduling G5/G6 work when the user requested only a concept or design.
