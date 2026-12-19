# BuildAnything skill

The skill edition runs inside Codex, Claude Code, or another host that loads `SKILL.md`. The host supplies reasoning and optional subagents; the skill uses local files and engineering tools. It needs no BuildAnything server, model API key, or nested CLI agent.

The skill is one package: its instructions and the engine that keeps project records. It needs Python 3.11 or newer and nothing else installed.

```text
python skills/package.py --install                        # Claude Code and Codex on this computer
python skills/package.py --zip buildanything-skill.zip    # one file for another computer
```

On another computer, unzip it into the host's skill folder and start a fresh session:

- Codex: `~/.codex/skills/`
- Claude Code: `~/.claude/skills/`
- Other hosts: load the skill entrypoint or install the folder using that host's skill mechanism.

Example: **Use $buildanything to design a USB clap lamp; stop at a sourced concept proposal.**

Project records live in the self-contained BuildAnything engine (`skills/buildanything/engine/`): `cobuilder plan` files requirements and tests, `cobuilder verify` runs a check against named files, and `tests summary` shows what is proven. It needs no model API key or running server. Run it from any folder with `python <skill>/scripts/engine.py <command>`; `view <id>` opens a small read-only page of the project's state.

The host maintains requirements, coordinates disciplines, builds deliverables, explains decisions, and records actual verification evidence. Projects made with the application continue in the same record; see [working with the engine](skills/buildanything/references/existing-projects.md).

## Ensuring your agent uses BuildAnything every time

Skills alone can fade over long conversations. To make an agent follow `/buildanything` consistently across every session:

1. **Pin a 3-line standing rule** in your host's always-on rules file (`~/.gemini/GEMINI.md` for Antigravity, `CLAUDE.md` for Claude Code, `AGENTS.md` for Codex, or `.cursor/rules`):
   ```markdown
   For any coding, hardware, firmware, or CAD build/edit task, follow the `buildanything` skill:
   run unit tests + `engine.py mistakes` + a blind `outside.py review` before claiming done,
   and explicitly report which checks ran vs. were skipped.
   ```
2. **Enforce mechanically in Git / CI:** Run `evidence_gate.py status`, unit tests, and domain checkers (`pcb_check.py`, `cad_check.py`, `fw_check.py`) in `.github/workflows/ci.yml` or a `pre-commit` hook so unverified or stale changes fail automatically.
3. **Ask for artifacts, not claims:** End prompts with *"use `/buildanything` and show me `mistakes` + `REVIEW.md`"* so the agent has to produce real command outputs rather than self-reporting "done".

---

<div align="center">

# BuildAnything

**A headless, AI-callable multi-agent hardware & software engineering platform — exposed via MCP, JSON CLI, and FastAPI HTTP API.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](backend/pyproject.toml)
[![FastMCP](https://img.shields.io/badge/MCP-26%20Tools%20%2B%203%20Resources-10B981)](backend/buildanything/mcp_server.py)
[![Agents](https://img.shields.io/badge/Engineering%20Team-31%20Specialist%20Agents-6366F1)](backend/buildanything/agent_specs.py)
[![Verified](https://img.shields.io/badge/End--to--End-Fusion%20CAD%20%2B%20MuJoCo%20Physics-F59E0B)](#live-proof-buttonless-imu-mouse-ring-0-to-g4-approved)

*Give BuildAnything a hardware product goal — or let an outer AI agent (Antigravity, Claude, Cursor, Codex) command it over MCP. BuildAnything runs a full multi-department engineering team (**Headquarters + Mechanical, Electrical, Software, Simulation, Procurement**) backed by an append-only **Ledger**, deterministic automatic checks, live external CAD/MCP bridges (e.g., **Autodesk Fusion**), and **3D MuJoCo physics simulation**.*

</div>

---

## Live Proof: Buttonless IMU Mouse Ring (`$0` → Gate `G4` Approved)

> **Proposal, Canva Slide Deck & Pitch Video:** Read the full concept proposal ([imu-mouse-ring-concept-proposal.md](docs/presentation/imu-mouse-ring-concept-proposal.md)), import the 12-slide **Canva-ready deck** ([IMU-Mouse-Ring-Concept-Proposal-Canva.pptx](docs/presentation/IMU-Mouse-Ring-Concept-Proposal-Canva.pptx)), open the browser keynote ([imu-mouse-ring-slides.html](docs/presentation/imu-mouse-ring-slides.html)), or watch the 720p pitch video ([imu-mouse-ring-pitch.mp4](docs/presentation/imu-mouse-ring-pitch.mp4)).

Everything below was designed, verified, simulated, and cost-optimized **100% headlessly** by BuildAnything's departments (commanded over CLI/MCP) in a single end-to-end test — including live **Autodesk Fusion** parametric modeling + native interference analysis (`fusion-mcp`), official datasheet extraction, **<$20/ring** BOM optimization, and **3D MuJoCo rigid-body simulation** wearing the exported Fusion STL meshes:

<table>
  <tr>
    <td align="center" width="52%">
      <img src="docs/assets/mujoco_ring_demo.gif" alt="3D MuJoCo Rigid-Body IMU Mouse Ring Simulation" width="100%" />
      <br />
      <sub><b>3D MuJoCo Rigid-Body Physics</b> — Clean single articulated index finger &amp; thumb sphere wearing the exported Autodesk Fusion buttonless signet-ring STL meshes (<code>M-01</code>, <code>M-02</code>, <code>M-13</code>), with live MuJoCo <code>&lt;gyro&gt;</code>, <code>&lt;accelerometer&gt;</code>, <code>&lt;touch&gt;</code> &amp; <code>&lt;rangefinder&gt;</code> sensors driving real click &amp; drag HID events.</sub>
    </td>
    <td align="center" width="48%">
      <img src="docs/assets/ring_cursor_demo.gif" alt="End-to-End IMU Ring Cursor & Gesture Simulation" width="100%" />
      <br />
      <sub><b>End-to-End Behavioral &amp; HID Simulation</b> — Real-time finger orientation, flush ring-band touch pad (<code>M-13</code>) + <code>LSM6DSOXTR</code> impulse fusion, cursor sweep, click/drag/scroll, and tremor rejection feeding unmodified firmware code.</sub>
    </td>
  </tr>
</table>

### Case Study Highlights (`imu-mouse-ring-auto`)

| Engineering Discipline | Verified Outcome (Zero Bypassed Gates) |
|---|---|
| **Mechanical CAD (Live Fusion MCP)** | Iterated live with owner feedback from a `50 × 24 mm` tray down to a **compact `21 × 15 mm` buttonless sculpted signet ring** (`19 mm` bore, `9 mm` band), **flush curved `M-13` thumb touch pad on the outer left ring band**, flush optical ToF window, 2 flush pogo charging contacts, **0 positive-volume solid overlaps** via Fusion's native `design.analyzeInterference`, exported to STEP + binary STL. |
| **Electrical & Safety** | **15 confirmed components**, **100% official manufacturer PDF datasheets** (`MDBT42Q-512KV2`, `LSM6DSOXTR`, `BQ25186DLHR`, `TPS7A0230`, `2N7002`, `NTCG103JF103FT1`, Murata/Yageo passives), **152 confirmed datasheet limits**, **17 nets** with **0 compatibility failures** (`17 pass / 0 fail`), and passed battery thermal/over-discharge protection review (`T12`). |
| **Software & Verification** | **3 device packages** (`ring`, `computer`, `ring-sim`) with **64 passing behavioral unit tests** covering buttonless single-tap left click, double-tap right click, hold-drag, tap+hold scroll, `0.25 g` IMU cross-check, and 5-byte BLE HID mouse report encoding/decoding. |
| **Procurement Cost-Down** | Active Change 3 + Change 4 per-ring BOM driven from `$80.35` down to **`~$16.50–$17.50 USD / ring`** (`<$20` target: JLCPCB `$2/5` PCB, LCSC `LSM6DSOXTR` `$3.79`, DigiKey `MDBT42Q` `$4.95`, Mouser `BQ25186` `$2.54`, compact `401015` 45 mAh cell). |
| **Simulation & MuJoCo Physics** | **R4 pointer latency:** `9.6 ms` (`≤250 ms`) · **R5 stillness drift:** `0 counts` over 10 s (`≤2 px`) · **R6/R7 gestures & scroll:** `9.6–188.5 ms` (`≤250 ms`) · **Hand tremor false clicks:** `0` · **R9 battery runtime:** `63.1 h` (`100 mAh`) / **`28.4 h` (`45 mAh` compact signet cell)** vs `≥4 h` target. |
| **Total AI API Spend** | **`~$5 USD`** from blank prompt through Gate `G4` approved + Fusion iterations + `<$20` BOM pass + full simulation & 3D MuJoCo physics. |

### Simulation Plots & 3D Keyframes

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/pointer_response.png" alt="R4 Pointer Response Latency" width="100%" />
      <br />
      <sub><b>R4 Pointer Latency</b> — First HID cursor motion in <code>9.6 ms</code> vs <code>250 ms</code> requirement.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/gesture_scroll_tremor.png" alt="R6 R7 Buttonless Gestures Scroll and Tremor Rejection" width="100%" />
      <br />
      <sub><b>R6/R7 Gestures, Scroll &amp; Tremor</b> — Touch + IMU click/drag/scroll within <code>250 ms</code>; <code>0</code> tremor false presses.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/duty_runtime.png" alt="R9 Battery Runtime Comparison 100 mAh vs 45 mAh" width="100%" />
      <br />
      <sub><b>R9 Active Duty Cycle &amp; Runtime</b> — Both <code>100 mAh</code> (<code>63.1 h</code>) and compact <code>45 mAh</code> (<code>28.4 h</code>) clear the <code>4 h</code> target.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/drift.png" alt="R5 Stillness Drift Over 10 Seconds" width="100%" />
      <br />
      <sub><b>R5 Stillness Drift</b> — Zero HID count drift over 10 seconds under realistic <code>LSM6DSOXTR</code> gyro noise &amp; bias estimation.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>View 3D MuJoCo Keyframes &amp; Live Rigid-Body Sensor Traces</b></summary>
<br />
<p align="center">
  <img src="docs/assets/mujoco_keyframes.png" alt="3D MuJoCo Keyframes Wearing Exported Fusion Ring STL" width="92%" />
</p>
<p align="center">
  <img src="docs/assets/mujoco_sensors_and_cursor.png" alt="MuJoCo Gyro, Accelerometer, Touch Sensor and HID Output" width="92%" />
</p>
</details>

---

## Architecture

BuildAnything is completely **headless** — zero React/Vite/Node runtime required. One unified facade ([engine.py](backend/buildanything/engine.py)) + policy-driven runner ([autopilot.py](backend/buildanything/autopilot.py)) serves all three AI/developer interfaces:

```mermaid
flowchart LR
    AI["Outer AI Agent / User\n(Antigravity, Claude, Cursor, Codex, CLI)"]
    AI -->|stdio / HTTP| MCP["FastMCP Server\n26 Tools + 3 Resources"]
    AI -->|JSON stdout| CLI["CLI\nuv run buildanything"]
    AI -->|REST / OpenAPI| API["FastAPI Server\n:8787/docs"]

    MCP --> ENG["BuildAnythingEngine\n+ Autopilot Policy Runner"]
    CLI --> ENG
    API --> ENG

    ENG --> HQ["Headquarters Orchestrator\n31 Specialist Agents"]
    HQ --> ME["Mechanical\nCadQuery + Fusion MCP"]
    HQ --> EE["Electrical\nDatasheets + Compat Checks"]
    HQ --> SW["Software\nCode Blocks + Test Runner"]
    HQ --> SIM["Simulation\nHeadless Physics + MuJoCo"]
    HQ --> PR["Procurement\nSupplier Quotes + BOM"]

    ME & EE & SW & SIM & PR --> LED["Append-Only Event Ledger\n& Deterministic Gate Verifier (G0–G6)"]
    ME -.->|Trusted MCP Write| FUS["External MCP Tools\n(Autodesk Fusion, etc.)"]
```

---

## Quick Start

Only **Python 3.11+** and [uv](https://docs.astral.sh/uv/) are required.

```bash
cd backend
uv sync
```

Set your LLM provider key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`) in your environment.

### 1. Connect as an MCP Server (Primary AI Interface)

Copy [mcp-config.example.json](mcp-config.example.json) into your MCP client config (Antigravity, Claude Desktop/Code, Cursor, Codex):

```json
{
  "mcpServers": {
    "buildanything": {
      "command": "uv",
      "args": ["--directory", "C:/Leisure/BuildAnything/backend", "run", "buildanything", "mcp"],
      "env": {
        "BUILDANYTHING_DATA": "C:/Leisure/BuildAnything/projects"
      }
    }
  }
}
```

Or expose streamable HTTP MCP on `:8788`:

```bash
# Windows
start.bat --mcp

# macOS / Linux / Git Bash
./start.sh --mcp
```

### 2. Command from the JSON CLI

```bash
cd backend

# One-command automated run from Idea -> Research -> Plan -> Check (Gate G4)
uv run buildanything run \
  --name "IMU Mouse Ring" \
  --aim "Compact wearable index-finger BLE HID mouse ring with IMU gestures." \
  --target-gate G4 \
  --max-spend 15 \
  --cost-budget 80

# Or command step-by-step in Commander Mode:
uv run buildanything projects
uv run buildanything status <project_id>
uv run buildanything advance <project_id>
uv run buildanything talk <project_id> Mechanical "Shrink the crown to 21x15 mm in Fusion and run interference analysis."
uv run buildanything talk <project_id> Simulation "Run a 3D MuJoCo physics simulation using the exported Fusion STL meshes."
uv run buildanything confirm <project_id> --types claim,requirement,task,component,parameter,net,test
uv run buildanything approve-gate <project_id> G4
uv run buildanything report <project_id> G4 --markdown
```

### 3. Run the Headless HTTP API

```bash
# Windows
start.bat

# macOS / Linux / Git Bash
./start.sh
```

Open **http://127.0.0.1:8787/docs** for interactive OpenAPI documentation:
- `GET /api/projects/{project_id}/status` — compact snapshot (gates, spend, open questions, blockers, pending counts, deliverables)
- `POST /api/projects/{project_id}/hq/advance` — synchronous Headquarters advance (no 60s wait)
- `POST /api/projects/{project_id}/autopilot` — policy-driven end-to-end runner
- `POST /api/projects/{project_id}/records/confirm-batch` — batch confirm verified proposals
- `POST /api/projects/{project_id}/electrical/nets/upsert` & `/merge` — edit or merge circuit nets
- `POST /api/services/asks/close-batch` — batch close department tool asks

---

## MCP Tool Reference (26 Tools + 3 Resources)

| Category | Tools / Resources |
|---|---|
| **Lifecycle & Autopilot** | `list_projects`, `create_project`, `get_project_status`, `advance_project`, `run_autopilot`, `create_and_run_project` |
| **Concept, Approvals & Gates** | `talk_concept`, `approve_concept`, `confirm_records`, `reject_records`, `decide_findings`, `answer_questions`, `approve_gate`, `get_gate_report`, `set_gate_criterion` |
| **Departments** | `talk_department`, `mechanical_tool`, `electrical_tool`, `software_tool`, `procurement_tool`, `changes_tool`, `tests_tool` |
| **External MCP Connections** | `connections_tool` (`list`, `requests`, `call`, `approve_write`, `reject_write`, `set_trust` — e.g. live Autodesk Fusion MCP) |
| **Files & Control** | `list_project_files`, `read_project_file`, `control_project` |
| **MCP Resources** | `buildanything://projects`, `buildanything://project/{project_id}/status`, `buildanything://project/{project_id}/report/{gate}` |

---

## Safety & Engineering Rigor

- **No bypassed gates:** Every stage gate (`G0` Intake → `G1` Concepts → `G2` Baseline → `G3` Interface Freeze → `G4` Design Review → `G5` Build → `G6` Test) requires `gatereport.blockers()` to be completely empty and all deterministic verifiers (CAD geometry, datasheet match, electrical compatibility, interface wiring, code tests) to pass.
- **Append-only audit trail:** Every proposal, change review, confirmation, test result, and approval is logged in `projects/<id>/ledger/events.jsonl` with an explicit actor.
- **Hard budget & round caps:** `max_spend_usd` and `max_rounds` prevent runaway API usage.
- **Verified-only auto-confirm:** Unverified datasheet extractions and safety-critical decisions pause for explicit review unless opted in.
- **Explicit write-trust for external tools:** External CAD/MCP writes (like running a Fusion script) require explicit approval or per-project `set_trust` before executing.

---

## Running Tests

```bash
cd backend
uv run pytest -q
```
