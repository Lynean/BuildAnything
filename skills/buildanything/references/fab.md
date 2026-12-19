# Fabrication & Release Packaging

Use this reference when preparing verified hardware or software deliverables for fabrication, procurement, or release. Always stop and ask the user before spending money, ordering boards/parts, or publishing externally.

## 1. Freshness Gate (No Stale Evidence)
Before packaging, verify every required check is bound to the current file hashes using `evidence_gate.py`:

```bash
python <skill>/scripts/evidence_gate.py record \
  --manifest evidence.json --id verify_design \
  --inputs bom.json kicad/layout_export.json cad/cad_export.json \
  -- python verify_design.py

python <skill>/scripts/evidence_gate.py status --manifest evidence.json
```

If any input changed after verification, `status` reports `STALE` and exits `1` — re-run the stale check before packaging.

## 2. Hardware Fab Pack (`fab_pack.py`)
Bundle Gerbers, drill files, pick-and-place CPL CSVs, standardized `bom.csv`, watertight 3D CAD exports (`.stl`/`.glb`/`.step`), `DOCS_INDEX.md`, and a SHA-256 `MANIFEST.json` into a single zip:

```bash
python <skill>/scripts/fab_pack.py \
  --bom hardware/bom.json \
  --kicad-dir hardware/kicad \
  --cad-dir hardware/cad \
  --docs-index hardware/DOCS_INDEX.md \
  --evidence hardware/evidence.json \
  --out-dir hardware/fab_release \
  --require-kicad
```

`fab_pack.py` refuses to build the archive if `--evidence` contains any `STALE`, `FAIL`, or `MISSING` check, or if any Gerber/drill/CPL/CAD deliverable is empty.

## 3. Software Release Checklist
- All tests and checks pass on a clean checkout (ideally via `.github/workflows/ci.yml`).
- Version/changelog updated; rollback path documented if the release touches persisted user data or schemas.
- Handover summary written (and reusable lessons optionally saved via the `digital-brain` skill).
