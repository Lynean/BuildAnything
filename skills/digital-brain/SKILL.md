---
name: digital-brain
description: Teach the developer at real engineering decision points and save distilled, reusable mental models, gotchas, and milestone handovers into a personal knowledge vault (Obsidian or local Markdown) without duplicating project plans. Use when asked to explain/save lessons to a digital brain or Obsidian vault, or at project milestone handovers.
---

# Digital Brain

Help the developer genuinely own what was built — and compound reusable engineering lessons across projects — without flooding them with textbook prose.

## Core Rules

1. **Teach at decision points, not every edit.**
   Only pause to teach when a real trade-off, architecture choice, datasheet catch, or root-cause bug occurs. Use 3–5 lines:
   - **What we chose:** concrete value/design.
   - **Why:** exact spec, constraint, or failure that forced it.
   - **What breaks if changed later:** the invariant to watch next time.
2. **Keep project truth separate from personal brain.**
   - Project files (`PLAN.md`, `bom.json`, `verify_design.py`, `ledger/`) own *this* project's live state.
   - The personal vault (Obsidian) owns **reusable cross-project mental models, failure modes, and milestone handovers** linked back to the project/datasheet. Never copy raw `PLAN.md` or BOM tables into the vault.
3. **Only save verified lessons.**
   Mark any unverified hypothesis explicitly as `Unverified`. Never save guessed numbers as facts.
4. **Confirm before writing to an external vault** unless the user asked to save notes or already configured `DIGITAL_BRAIN_VAULT`.

## Saving Notes (`scripts/brain_note.py`)

Write structured Obsidian-compatible Markdown notes with YAML frontmatter (`date`, `type`, `project`, `tags`, `source`):

```bash
python <skill>/scripts/brain_note.py \
  --vault "${DIGITAL_BRAIN_VAULT:-./docs/brain}" \
  --title "LiPo 0.5C Charge Limit on Ultra-Small Cells" \
  --type lesson \
  --project "MouseRing CDE3301" \
  --tags hardware battery lipo \
  --source "LP551215.pdf" \
  --what "Set MCP73831 Rprog to 47 kOhm (21.3 mA nom, 22.8 mA max)." \
  --why "LP551215 50 mAh cell caps charge current at 25 mA (0.5C), not 1C." \
  --breaks "Using 22 kOhm (45.5 mA) over-charges the cell by +82%."
```

If the Obsidian plugin/CLI is installed, you can also open or search the vault directly through it.
