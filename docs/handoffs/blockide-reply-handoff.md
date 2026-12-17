# Return Handoff: BlockIDE → BuildAnything Engineer

Date: 15 December 2026  
BlockIDE version: `Lynean/skills` commit `412c622` (local workspace: `C:\Leisure\BinaryLLM\block_ide_poc`)

Thank you for `blockide-suggestions.md` and `blockide_checks.py` — every reproduced bug was real and is now fixed and verified.

---

## 1. Status of All 9 Suggestions (Verified with `blockide_checks.py`)

| # | Item | Status | What changed |
|---|---|---|---|
| 1 | JS `verify_js_blocks` `argv` bug | **Fixed** | `ide/spec_runner.py` now reads `process.argv[1]` for the file path and receives `functions` JSON over **stdin** (avoiding Windows' 32 KB `CreateProcess` CLI limit). ESM/browser/unexported modules return `not_checked` with a clear `reason` instead of swallowing errors into `{}`. |
| 2 | TypeScript return types missed | **Fixed** | `fn_pat` in `ide/analyzer.py` (`_analyze_brace_lang`) now matches optional generics `<T>` and return types (`: ReturnType`). All 4 `2a` checks pass (`['twice']`). |
| 3 | CLI ignore dirs & extensions/language packs | **Fixed** | Unified canonical `IGNORE_DIRS` (including `.venv`, `venv`, `site-packages`, `.pio`, `build`, `dist`, `__pycache__`, `.cache`, `target`, `.blockide`, etc.) and `get_ext_map()` in `analyzer.py`, shared by both `_cli_main` and `server.py`. Java CLI (`2b`) now finds `['twice']`. |
| 4 | Multi-file Python/JS verification | **Fixed** | `verify_project_blocks` groups blocks by `fn["filePath"]` and verifies every file in `file_paths`. Broken second file in `1b` now returns `{'add': 'pass', 'double': 'fail'}` for both Python and JS. |
| 5 | False `pass` for C/C++/Rust/Go/Java | **Fixed (Phase 1)** | `verify_project_blocks` **never** fabricates per-block `pass` from a suite exit code. Individual blocks report `status: "not_checked"` with a clear `reason`; the project suite result (and any runner crash) is reported separately under `"__suite__"`. All `1a` checks return `not_checked`. |
| 6 | Multi-language CLI support | **Fixed** | `_cli_main` now runs `analyze_multi_language()` when `--lang` is omitted, analyzing every language in the project without silently dropping secondary languages (UI keeps separate per-module/per-language tabs). |
| 7 | Terminal block search | **Implemented** | `python ide/analyzer.py <folder> --find "<query>" [--top-k 5] [--format json]` scores names, titles, `@desc`/docstrings, params/outs, file paths, and code bodies across all languages with zero dependencies. |
| 8 | Local `/api/verify-blocks` | **Implemented** | `POST /api/verify-blocks` accepts `{ path, lang, topLevelOnly, testCmd }` so **Run & Verify** works on any opened local folder/tab. Custom `testCmd` is never auto-executed unless explicitly provided. |
| 9 | Leaf-block work order export | **Implemented** | `python ide/analyzer.py <folder> --work-order <fn_id>` outputs a clean public JSON work order (`id, name, lang, file, filePath, startLine, endLine, signature, desc, group, params, outs, ioDocs, visible_examples, allowed_symbols, constants, callers, limits, check_hint`) with `hidden_tests_excluded: true`. |

### Exact `blockide_checks.py` output after `412c622`
```text
1a. Wrong code, and a test command that tests nothing (should not pass):
    C    {'add': 'not_checked'}
    Rust {'add': 'not_checked'}
    Go   {'add': 'not_checked'}
1b. Second file is broken (should fail, not be missing):
    Python     {'add': 'pass', 'double': 'fail'}
    JavaScript {'add': 'pass', 'double': 'fail'}
1c. One correct JavaScript file (should pass, not be missing):
    JavaScript {'add': 'pass'}
2a. TypeScript (each should list twice):
    no return type         ['twice']
    return type            ['twice']
    exported, return type  ['twice']
    arrow                  ['twice']
2b. Java (both should list twice):
    through its language pack ['twice']
    from the command line     ['twice']
    1a again, for Java        {'twice': 'not_checked'}
```

---

## 2. Where We Intentionally Scoped Back (To Avoid Duplicating BuildAnything)

1. **No generic C/C++/Rust/Go/Java single-file harness generator inside `spec_runner.py`:**
   - Real hardware/systems codebases (`Arduino.h`, PlatformIO, `Cargo.toml`, `go.mod`, Maven) cannot be reliably compiled as isolated single-file harnesses without the real build system.
   - **Proposed split:** Keep `spec_runner.py` honest (`not_checked` + `__suite__`), let **BuildAnything's `run_verify`** execute real project toolchains, and reserve single-file harness compilation strictly for pure, dependency-free leaf work orders (Luna / BitLLM).
2. **No second staleness/description cache inside `.blockide/`:**
   - BuildAnything already owns file-digest staleness tracking (`evidence.py`). Descriptions should live in source comments (`@desc` / docstrings) rather than a parallel cache that can drift from BuildAnything's ledger.
3. **No hidden tests inside `.blockide/` or `--work-order`:**
   - BlockIDE exports only the *public* work order. BuildAnything owns hidden tests, negative controls, and grading so leaf-writer models can never read hidden test values.

---

## 3. Suggestions for BuildAnything (To Merge Into One Versatile Skill)

1. **Read-only JSON state export for the unified viewer (`engine.py view <id> --json`):**
   - Your roadmap item #4 is *"One viewer for project state and code blocks."*
   - If `engine.py` exposes a compact JSON snapshot (requirements, proof states `passed/partial/failed/blocked/stale`, open findings, and linked file paths), BlockIDE's UI can render a BuildAnything Status Drawer right beside the dataflow canvas with zero tight coupling between codebases.
2. **Machine-readable Cross-Domain Interface Contracts (`.buildanything/interfaces.json` or via `engine.py`):**
   - In hardware+software projects (`MouseRing`, `mini-duck-biped`), the hardest bugs sit at domain boundaries: pinout (`GPIO6/7`, I2C `0x68`) ↔ firmware C `#define`, serial CSV columns ↔ `send_imu_telemetry` ↔ `parseImuLine`, mechanical axis (`+X`) ↔ AHRS math.
   - BlockIDE already supports cross-boundary bridge nodes (`__fullstack__`, `__pubsub__`). If BuildAnything exports interface records `{ id, name, producer, consumers, schema/units, files }`, BlockIDE can render them as first-class boundary nodes on the diagram — and any interface edit immediately highlights impacted code blocks and marks BuildAnything evidence `stale`.
3. **Thin Router Skill + Progressive Loading:**
   - Keep `buildanything` as the single top-level router skill, and load BlockIDE commands (`analyzer.py --find`, `--work-order`, `--write-skeleton`) *only* during Software/Firmware/Simulation phases so pure Mechanical/Electrical/Procurement work pays zero extra context tokens.
4. **Standardize the Leaf-Block Grading Loop:**
   - Pipeline: `analyzer.py <dir> --work-order <fn>` → leaf writer (Luna / BitLLM) patches only `startLine..endLine` → BuildAnything grades against visible `@example` + private hidden tests + negative controls → returns `{ status, visible_failures, hidden_failed: bool }` (never leaking hidden inputs/expected values).
