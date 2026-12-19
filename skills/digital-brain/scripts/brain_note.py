"""Write clean, Obsidian-compatible Markdown notes to a personal digital brain vault.

Creates YAML-frontmatter notes under <vault>/<subdir>/<slug>.md without overwriting
unrelated files. Defaults to ./docs/brain if no --vault or DIGITAL_BRAIN_VAULT is set.
"""

from __future__ import annotations

import argparse
import os
import re
from datetime import date
from pathlib import Path


def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text.strip().lower()).strip("-")
    return s or "note"


def write_note(
    vault: Path,
    title: str,
    note_type: str,
    project: str,
    tags: list[str],
    what: str,
    why: str,
    breaks: str,
    source: str = "",
    subdir: str = "engineering",
) -> Path:
    target_dir = vault / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{_slug(title)}.md"

    tag_list = ", ".join(sorted({t.strip().lstrip("#") for t in tags if t.strip()}))
    lines = [
        "---",
        f'title: "{title.replace(chr(34), chr(39))}"',
        f"date: {date.today().isoformat()}",
        f"type: {note_type}",
        f'project: "{project.replace(chr(34), chr(39))}"',
        f"tags: [{tag_list}]",
    ]
    if source.strip():
        lines.append(f'source: "{source.replace(chr(34), chr(39))}"')
    lines.extend([
        "---",
        "",
        f"# {title}",
        "",
        f"- **What we chose:** {what.strip()}",
        f"- **Why:** {why.strip()}",
        f"- **What breaks if changed:** {breaks.strip()}",
    ])
    if source.strip():
        lines.append(f"- **Source / Evidence:** `{source.strip()}`")
    lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write a distilled engineering note to an Obsidian / Markdown vault.")
    ap.add_argument("--vault", type=Path, default=Path(os.environ.get("DIGITAL_BRAIN_VAULT", "docs/brain")))
    ap.add_argument("--subdir", default="engineering", help="Subfolder inside the vault (default: engineering)")
    ap.add_argument("--title", required=True)
    ap.add_argument("--type", dest="note_type", default="lesson", choices=["lesson", "decision", "handover", "gotcha"])
    ap.add_argument("--project", required=True)
    ap.add_argument("--tags", nargs="*", default=[])
    ap.add_argument("--source", default="")
    ap.add_argument("--what", required=True)
    ap.add_argument("--why", required=True)
    ap.add_argument("--breaks", required=True)
    args = ap.parse_args(argv)

    out = write_note(
        vault=args.vault,
        title=args.title,
        note_type=args.note_type,
        project=args.project,
        tags=args.tags,
        what=args.what,
        why=args.why,
        breaks=args.breaks,
        source=args.source,
        subdir=args.subdir,
    )
    print(f"SAVED: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
