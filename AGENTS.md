# BuildAnything — AI Co-Builder & Live Hardware Playbook (`AGENTS.md`)

> Fast-start reference for frontier AI sessions (Antigravity, Claude Code, Codex, etc.) operating BuildAnything as a first-class **Co-Builder** alongside live CAD/PCB bridges and the parallel **Mentor** agent.

---

## Skill edition (primary co-builder workflow)

Use [`skills/buildanything/SKILL.md`](skills/buildanything/SKILL.md) for host-driven engineering work. The host supplies reasoning and optional native subagents. The engine (run from the terminal with `python skills/buildanything/scripts/engine.py <command>`) keeps the single record of requirements, tests and results; `engine.py view <id>` opens a small read-only state page; Mission Control is optional. `python skills/package.py --install` packages the engine with the skill; modules the skill uses must start on plain Python, so load outside libraries through `extras.later` and models through `schema`. No internal model API or nested agent CLI is needed. Preserve the user's chosen scope and existing project records.

The commands below drive the engine. Projects with an existing `ledger/events.jsonl` are engine projects: inspect pause/directives, and set `BUILDANYTHING_MENTOR_LOCAL_ONLY=1` on bookkeeping invocations. Do not launch internal agent runs as part of the skill workflow.

---

## 1. Environment & Quick Commands (Windows)
- **Python venv:** `backend\.venv\Scripts\python.exe`
- **Mission Control GUI + API:** `start.bat` (or `backend\.venv\Scripts\python.exe -m buildanything.cli serve --port 8787`) → `http://127.0.0.1:8787/`
- **MCP Server:** `backend\.venv\Scripts\python.exe -m buildanything.cli mcp`
- **Windows Sandbox Note:** Commands that run `asyncio.new_event_loop()`, bind localhost sockets, talk to `fusion-mcp` / `altium-designer-mcp`, or commit/push Git need network/loopback permissions outside a restricted sandbox.

---

## 2. Standard Co-Builder Loop (Fastest, $0 Inner-LLM Spend)
1. **Create or inspect a project:**
   ```powershell
   backend\.venv\Scripts\python.exe -m buildanything.cli create --name "MyProject" --aim "..." --gate-profile advisory --builder-mode hybrid
   backend\.venv\Scripts\python.exe -m buildanything.cli cobuilder <project_id> context
   ```
   - `gate_profile`: `rapid` (software/prototype, zero gates), `advisory` (checklist, non-blocking), `strict` (physical hardware G0→G6).
   - `builder_mode`: `hybrid` (external AI + internal agents), `external_ai`, `internal_agents`.
   - Always check `paused` and `directivesText` from `cobuilder context` (Human locked directives have highest authority).
2. **Build code / CAD / PCB directly in `projects/<project_id>/`.**
3. **Verify deterministically (logged to ledger & Mission Control):**
   ```powershell
   backend\.venv\Scripts\python.exe -m buildanything.cli cobuilder <project_id> verify --params '{"title":"Pytest Suite","cwd_rel":"software","files":["software"],"command":["C:/Leisure/BuildAnything/backend/.venv/Scripts/python.exe","-m","pytest","-q"]}'
   ```
   `files` lists the project-relative files or folders the check covers. Only a check that lists them can back a requirement's test, and it stops counting when one of them changes. Cite its `eventId` in `evidence_events` with `tests <project_id> propose_result`.
4. **Register deliverable & commit project repo:**
   ```powershell
   backend\.venv\Scripts\python.exe -m buildanything.cli cobuilder <project_id> deliverable --params '{"department":"Software","title":"...","summary":"...","files":["..."],"commit":true}'
   ```
5. **Parallel Mentor (read-only explainer):**
   - Automatically triggers in parallel on completed tasks when `auto_explain` is ON (fast model tier if keyed, grounded local fallback offline).
   - Manual backfill or Co-Builder note: `buildanything mentor <project_id> explain --params '{"limit":5}'` or `record`.

---

## 3. Calling Live Connected Tools (`connections`)
```powershell
backend\.venv\Scripts\python.exe -m buildanything.cli connections list
backend\.venv\Scripts\python.exe -m buildanything.cli connections call --project-id <pid> --params '{"connection":"<id>","operation":"<op>","allow_writes":true,"params":{...}}'
```
- Accepts `connection`, `connection_id`, `service`, or `id` as the connector key.
- Grant per-project write trust for internal agents with `connections set_trust`.

### Autodesk Fusion 360 (`fusion-mcp`)
- `run_script` expects `{"script": "...", "read_only": false}` (`read_only` in snake_case).
- **Never** call `adsk.doEvents()` inside Fusion scripts (can hang the MCP handler).
- Always define `def run(context): pass` at the end of Fusion scripts to avoid harmless wrapper `NameError`.
- Export `.step` / `.stl` / `.dxf` straight to `projects/<project_id>/mechanics/cad/` and visually verify renders.

### Altium Designer 25 (`altium-designer-mcp` — Live `X2.EXE` Bridge)
- Template version-controlled at `backend/buildanything/builtin_skills/service-connector/examples/altium-live-mcp/server.py`; active instance in `projects/_app/mcp_bridges/altium-designer-mcp/server.py`.
- **Keep Altium Designer open** with no modal dialog blocking it (`check_altium_environment` reports `"running": true` and live `pid`; cold-starting `X2.EXE` can time out).
- Key live tools: `check_altium_environment`, `ping_altium`, `create_schematic_from_spec`, `build_pcb_from_spec`, `run_altium_script`.
- **DelphiScript rules in AD25:**
  - Always pass a **raw command string** to Windows `subprocess.Popen(cmd_str)` (never an argv list) so `CreateProcessW` does not backslash-escape quotes in `-RScriptingSystem:RunScript(ProjectName="..."|ProcName="Unit.pas>Proc")`.
  - **No nested procedures** inside a DelphiScript `Procedure` — define all helpers as top-level procedures.
  - **No `RaiseException(...)`** — log JSON errors via `TStringList.SaveToFile` and `Exit;`.
  - For schematic wires (`ISch_Wire`), use `SetState_VerticesCount(2)` + 1-based `SetState_Vertex(1, Point(...))`, `SetState_Vertex(2, Point(...))`.

### BuildAnything Electrical Ledger (`electrical`)
- Valid `NetIn` pin roles are strictly: `power_in`, `power_out`, `gnd`, `input`, `output`, `io`, `pullup`.
- I²C buses (`SDA` / `SCL`) require explicit `pullup` resistors to `VDD` to pass BuildAnything DRC cleanly.

---

## 4. UI & Code Style Conventions
- **Module description blocks:** Open every new Python module with a crisp 2–6 line plain-English docstring stating what it owns, what code enforces vs. AI, and its hard non-goals/boundaries. The parallel **Mentor** extracts these blocks automatically when explaining tasks.
- **Mission Control UI (`backend/buildanything/ui/`):** Zero-build vanilla ES module SPA (`index.html`, `app.js`, `styles.css`). **Night-Factory theme:** neutral grey-black surfaces (`#0c0d0f` / `#141518` / `#1c1e22`), crisp colored highlights & outlines, **zero CSS gradients**, **zero `box-shadow` glows**, and **zero emojis** (enforced by `test_batch_h_mentor_and_ui.py`).
- **Canvas 2D performance:** Never use `ctx.filter` (causes severe FPS drop on Windows browsers); use pre-baked offscreen radial sprites instead.
