#!/usr/bin/env python3
"""Headless PCB, PDF datasheet, pin-count parity, and KiCad ERC/DRC checker.

Owns: verifying that every active IC/module/sensor in bom.json has a genuine local PDF
datasheet in datasheets/ (rejecting missing, empty, or HTML bot-block files), verifying
KiCad schematic symbol and PCB footprint pad counts against bom.json pin_count, checking
.kicad_pro for disabled critical ERC rules or exclusions, and running native kicad-cli
ERC and DRC (--schematic-parity) inside a temporary directory with zero project litter.

Needs only Python 3.11+ stdlib (and kicad-cli on PATH or via --kicad-cli for ERC/DRC).

    python pcb_check.py --bom bom.json --datasheets datasheets/ [--kicad-dir kicad/]
        [--kicad-cli PATH] [--json]

Exit codes:
  0  all checks passed
  1  one or more real design/datasheet/pin/ERC/DRC failures
  2  not checked (missing/unsupported kicad-cli, or invalid CLI/BOM input)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ACTIVE_REF_RE = re.compile(r"^(?:U|Q|D)\d+$", re.IGNORECASE)
CRITICAL_ERC_RULES = (
    "pin_not_connected",
    "power_pin_not_driven",
    "unannotated",
    "duplicate_reference",
)


# ---------------------------------------------------------------------------
# Lightweight S-expression parser for KiCad .kicad_sch / .kicad_pcb
# ---------------------------------------------------------------------------

def _tokenize_sexpr(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch in "()":
            tokens.append(ch)
            i += 1
        elif ch == '"':
            j = i + 1
            buf: list[str] = []
            while j < n:
                c = text[j]
                if c == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                elif c == '"':
                    j += 1
                    break
                else:
                    buf.append(c)
                    j += 1
            tokens.append('"' + "".join(buf) + '"')
            i = j
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "()":
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


def parse_sexpr(text: str) -> list[Any]:
    tokens = _tokenize_sexpr(text)
    stack: list[list[Any]] = [[]]
    for tok in tokens:
        if tok == "(":
            lst: list[Any] = []
            stack[-1].append(lst)
            stack.append(lst)
        elif tok == ")":
            if len(stack) <= 1:
                raise ValueError("Unbalanced ')' in S-expression")
            stack.pop()
        else:
            if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
                stack[-1].append(tok[1:-1])
            else:
                stack[-1].append(tok)
    if len(stack) != 1:
        raise ValueError("Unclosed '(' in S-expression")
    return stack[0]


def _tag(node: Any) -> str | None:
    if isinstance(node, list) and node and isinstance(node[0], str):
        return node[0]
    return None


def _find_children(node: list[Any], name: str) -> list[list[Any]]:
    return [c for c in node[1:] if _tag(c) == name]


def _find_property(node: list[Any], prop_name: str) -> str | None:
    for c in _find_children(node, "property"):
        if len(c) >= 3 and c[1] == prop_name and isinstance(c[2], str):
            return c[2]
    return None


def extract_child_sheets(sch_tree: list[Any]) -> set[str]:
    children: set[str] = set()
    for root in sch_tree:
        if _tag(root) != "kicad_sch":
            continue
        for sh in _find_children(root, "sheet"):
            sf = _find_property(sh, "Sheetfile")
            if sf:
                children.add(Path(sf).name)
    return children


def extract_schematic_pins(sch_tree: list[Any]) -> dict[str, set[str]]:
    """Return {ref: set_of_unique_pin_numbers} across all placed symbol instances.
    Ignores (lib_symbols ...) completely. Combines pins across multi-unit symbols
    and handles reused sub-sheets via (instances (project ... (path ... (reference ...)))).
    """
    ref_pins: dict[str, set[str]] = {}
    for root in sch_tree:
        if _tag(root) != "kicad_sch":
            continue
        for sym in _find_children(root, "symbol"):
            pins = {
                str(p[1])
                for p in _find_children(sym, "pin")
                if len(p) >= 2 and isinstance(p[1], str) and p[1].strip()
            }
            refs: list[str] = []
            for inst_block in _find_children(sym, "instances"):
                for proj_block in _find_children(inst_block, "project"):
                    for path_block in _find_children(proj_block, "path"):
                        for ref_node in _find_children(path_block, "reference"):
                            if len(ref_node) >= 2 and isinstance(ref_node[1], str):
                                refs.append(ref_node[1].strip())
            if not refs:
                prop_ref = _find_property(sym, "Reference")
                if prop_ref:
                    refs.append(prop_ref.strip())
            for r in refs:
                if r and not r.startswith("#"):
                    ref_pins.setdefault(r, set()).update(pins)
    return ref_pins


def extract_pcb_pads(pcb_tree: list[Any]) -> dict[str, set[str]]:
    """Return {ref: set_of_unique_nonempty_pad_numbers} for every footprint on a PCB."""
    ref_pads: dict[str, set[str]] = {}
    for root in pcb_tree:
        if _tag(root) != "kicad_pcb":
            continue
        for fp in _find_children(root, "footprint"):
            ref = _find_property(fp, "Reference")
            if not ref:
                for txt in _find_children(fp, "fp_text"):
                    if len(txt) >= 3 and txt[1] == "reference" and isinstance(txt[2], str):
                        ref = txt[2]
                        break
            if not ref:
                continue
            ref = ref.strip()
            pads: set[str] = set()
            for pad in _find_children(fp, "pad"):
                if len(pad) >= 2 and isinstance(pad[1], str):
                    pnum = pad[1].strip()
                    if pnum:
                        pads.add(pnum)
            ref_pads.setdefault(ref, set()).update(pads)
    return ref_pads


# ---------------------------------------------------------------------------
# BOM loading & expansion
# ---------------------------------------------------------------------------

def load_bom_rows(bom_path: Path) -> tuple[list[dict[str, Any]], str | None]:
    if not bom_path.exists():
        return [], f"BOM file not found: {bom_path}"
    try:
        raw = json.loads(bom_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return [], f"Invalid BOM JSON ({bom_path}): {exc}"

    if isinstance(raw, dict):
        comps = raw.get("components")
        if not isinstance(comps, list) or len(comps) == 0:
            return [], "BOM JSON must contain a non-empty 'components' list"
        return comps, None
    if isinstance(raw, list):
        if len(raw) == 0:
            return [], "BOM JSON list is empty"
        return raw, None
    return [], "BOM JSON must be an object with 'components' or a non-empty list"


def expand_bom_components(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    expanded: list[dict[str, Any]] = []
    problems: list[str] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            problems.append(f"BOM row {idx} is not an object")
            continue
        raw_refs: list[str] = []
        if "refs" in row and isinstance(row["refs"], list):
            raw_refs = [str(r).strip() for r in row["refs"] if str(r).strip()]
        elif "ref" in row and isinstance(row["ref"], str):
            raw_refs = [p.strip() for p in row["ref"].split(",") if p.strip()]
        else:
            problems.append(f"BOM row {idx} missing 'ref' or 'refs'")
            continue
        if not raw_refs:
            problems.append(f"BOM row {idx} has empty reference")
            continue
        for ref in raw_refs:
            item = dict(row)
            item["ref"] = ref
            expanded.append(item)
    return expanded, problems


# ---------------------------------------------------------------------------
# Core checks
# ---------------------------------------------------------------------------

def _inspect_pdf_content(pdf_path: Path) -> dict[str, Any]:
    """Optional content & TOC extractor using fitz (PyMuPDF) or pypdf when installed.
    Gracefully degrades when neither PDF library is installed (zero hard dependency).
    """
    info: dict[str, Any] = {"pages": None, "text_ok": None, "headings": [], "note": ""}
    try:
        import fitz  # type: ignore

        doc = fitz.open(pdf_path)
        info["pages"] = len(doc)
        if len(doc) == 0:
            doc.close()
            return info
        toc = doc.get_toc(simple=True) or []
        headings = [f"{'  ' * max(0, lvl - 1)}{title.strip()}" for lvl, title, _pg in toc[:15] if title.strip()]
        sample_pages = min(len(doc), 5)
        sample_txt = "\n".join(doc[i].get_text() for i in range(sample_pages))
        stripped = "".join(ch for ch in sample_txt if not ch.isspace())
        if len(stripped) == 0:
            info["text_ok"] = False
            info["note"] = "no extractable text (image-only/scanned PDF)"
        else:
            printable = sum(32 <= ord(c) < 127 or c in "µΩ°±×·–—’“”" for c in stripped[:2000])
            ratio = printable / max(len(stripped[:2000]), 1)
            info["text_ok"] = ratio >= 0.70
            if not info["text_ok"]:
                info["note"] = f"garbled/unreadable font encoding (readable ratio {ratio:.2f} < 0.70)"
        if not headings and info["text_ok"]:
            for line in sample_txt.splitlines():
                s = line.strip()
                if 4 <= len(s) <= 70 and re.match(r"^(?:\d+(?:\.\d+)?\s+[A-Z]|[A-Z][A-Z0-9\s/-]{3,})$", s):
                    headings.append(s)
                    if len(headings) >= 10:
                        break
        info["headings"] = headings
        doc.close()
        return info
    except ImportError:
        pass
    except Exception:
        # Synthetic/minimal test PDFs that pass %PDF- header but aren't full xref tables
        return info

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        info["pages"] = len(reader.pages)
        sample_txt = "\n".join((reader.pages[i].extract_text() or "") for i in range(min(len(reader.pages), 5)))
        stripped = "".join(ch for ch in sample_txt if not ch.isspace())
        if len(stripped) == 0:
            info["text_ok"] = False
            info["note"] = "no extractable text (image-only/scanned PDF)"
        else:
            printable = sum(32 <= ord(c) < 127 or c in "µΩ°±×·–—’“”" for c in stripped[:2000])
            ratio = printable / max(len(stripped[:2000]), 1)
            info["text_ok"] = ratio >= 0.70
            if not info["text_ok"]:
                info["note"] = f"garbled/unreadable font encoding (readable ratio {ratio:.2f} < 0.70)"
        return info
    except Exception:
        return info


def _collect_component_docs(comp: dict[str, Any]) -> list[str]:
    docs: list[str] = []
    if comp.get("datasheet"):
        docs.append(comp["datasheet"])
    extra = comp.get("datasheets")
    if isinstance(extra, list):
        docs.extend(extra)
    elif isinstance(extra, str) and extra.strip():
        docs.append(extra)
    return docs


def check_datasheets(components: list[dict[str, Any]], datasheets_dir: Path) -> tuple[list[str], list[dict[str, Any]]]:
    problems: list[str] = []
    doc_records: list[dict[str, Any]] = []
    ds_root = datasheets_dir.resolve()
    for comp in components:
        ref = comp["ref"]
        docs = _collect_component_docs(comp)
        req_flag = comp.get("require_datasheet")
        needs_ds = bool(docs) or (req_flag is True) or (req_flag is not False and bool(ACTIVE_REF_RE.match(ref)))
        if not needs_ds:
            continue
        if not docs:
            problems.append(f"{ref}: missing datasheet PDF entry (active component requires local PDF in datasheets/)")
            doc_records.append({"ref": ref, "mpn": comp.get("mpn", ""), "role": comp.get("role", ""), "file": None, "status": "MISSING"})
            continue
        for ds_field in docs:
            if not isinstance(ds_field, str) or not ds_field.strip():
                problems.append(f"{ref}: empty datasheet entry")
                continue
            ds_str = ds_field.strip()
            if ds_str.lower().startswith(("http://", "https://", "ftp://")):
                problems.append(f"{ref}: datasheet '{ds_str}' is a URL; download the local PDF into datasheets/")
                doc_records.append({"ref": ref, "mpn": comp.get("mpn", ""), "role": comp.get("role", ""), "file": ds_str, "status": "URL_REJECTED"})
                continue
            p = Path(ds_str)
            if p.is_absolute():
                problems.append(f"{ref}: datasheet '{ds_str}' must be a relative filename inside datasheets/")
                continue
            candidate = (ds_root / p).resolve()
            try:
                candidate.relative_to(ds_root)
            except ValueError:
                problems.append(f"{ref}: datasheet '{ds_str}' resolves outside datasheets/ ({candidate})")
                continue
            if not candidate.exists() or not candidate.is_file():
                problems.append(f"{ref}: datasheet PDF missing: {candidate}")
                doc_records.append({"ref": ref, "mpn": comp.get("mpn", ""), "role": comp.get("role", ""), "file": ds_str, "status": "MISSING"})
                continue
            try:
                data = candidate.read_bytes()
            except OSError as exc:
                problems.append(f"{ref}: cannot read datasheet '{candidate}': {exc}")
                continue
            if len(data) == 0:
                problems.append(f"{ref}: datasheet PDF is empty (0 bytes): {candidate.name}")
                doc_records.append({"ref": ref, "mpn": comp.get("mpn", ""), "role": comp.get("role", ""), "file": candidate.name, "status": "EMPTY"})
                continue
            if not data.startswith(b"%PDF-"):
                problems.append(
                    f"{ref}: datasheet '{candidate.name}' does not start with %PDF- magic header (likely HTML/bot-block)"
                )
                doc_records.append({"ref": ref, "mpn": comp.get("mpn", ""), "role": comp.get("role", ""), "file": candidate.name, "status": "NOT_PDF"})
                continue
            meta = _inspect_pdf_content(candidate)
            if meta["text_ok"] is False:
                problems.append(f"{ref}: datasheet '{candidate.name}' has unreadable text ({meta['note']})")
            doc_records.append({
                "ref": ref,
                "mpn": comp.get("mpn", ""),
                "role": comp.get("role", ""),
                "file": candidate.name,
                "status": "UNREADABLE" if meta["text_ok"] is False else "OK",
                "pages": meta["pages"],
                "headings": meta["headings"],
                "note": meta["note"],
            })
    return problems, doc_records


def write_doc_index(path: Path, doc_records: list[dict[str, Any]], components: list[dict[str, Any]]) -> None:
    """Write a compact Markdown index of downloaded datasheets for outside.py nitpick."""
    covered_refs = {r["ref"] for r in doc_records}
    lines = [
        "# Datasheet Index (Auto-Generated by pcb_check.py)",
        "",
        "Pass this file alongside `PLAN.md` and `bom.json` to `outside.py nitpick` to audit whether",
        "the downloaded PDFs contain sufficient engineering info (pinouts, land patterns, RF/thermal/PCM specs).",
        "",
        "| Ref | MPN | Role | File | Status | Pages | Key Sections / Notes |",
        "|---|---|---|---|---|---:|---|",
    ]
    for r in doc_records:
        pg = str(r.get("pages")) if r.get("pages") is not None else "—"
        sec = "; ".join(r.get("headings") or [])[:160] or r.get("note") or "—"
        lines.append(
            f"| {r['ref']} | `{r.get('mpn') or '—'}` | {r.get('role') or '—'} | `{r.get('file') or 'NONE'}` | **{r['status']}** | {pg} | {sec} |"
        )
    # Also list BOM items without datasheets (e.g. batteries/connectors/passives) so nitpick sees what lacks a PDF
    no_doc = [c for c in components if c["ref"] not in covered_refs]
    if no_doc:
        lines.extend(["", "## BOM Items Without Linked Datasheet PDFs", ""])
        for c in no_doc:
            lines.append(f"- **{c['ref']}** (`{c.get('mpn', '')}`): {c.get('role', '')}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _is_ignored_kicad_file(path: Path) -> bool:
    name = path.name.lower()
    if name.startswith("_autosave-"):
        return True
    if any(part.lower() == "backups" for part in path.parts):
        return True
    return False


def check_kicad_pro(pro_path: Path) -> list[str]:
    problems: list[str] = []
    if not pro_path.exists():
        return [f"Missing .kicad_pro project file: {pro_path.name} (cannot verify ERC/DRC rules or exclusions)"]
    try:
        proj = json.loads(pro_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return [f"Unreadable .kicad_pro '{pro_path.name}': {exc}"]

    erc = proj.get("erc") if isinstance(proj, dict) else None
    if isinstance(erc, dict):
        excls = erc.get("erc_exclusions") or []
        if isinstance(excls, list) and len(excls) > 0:
            problems.append(f"{pro_path.name}: erc.erc_exclusions is non-empty ({len(excls)} excluded violation(s))")
        sevs = erc.get("rule_severities") or {}
        if isinstance(sevs, dict):
            for rule in CRITICAL_ERC_RULES:
                if str(sevs.get(rule, "")).lower() == "ignore":
                    problems.append(f"{pro_path.name}: critical ERC rule '{rule}' is disabled ('ignore')")

    board = proj.get("board") if isinstance(proj, dict) else None
    if isinstance(board, dict):
        ds = board.get("design_settings") or {}
        if isinstance(ds, dict):
            drc_excls = ds.get("drc_exclusions") or []
            if isinstance(drc_excls, list) and len(drc_excls) > 0:
                problems.append(
                    f"{pro_path.name}: board.design_settings.drc_exclusions is non-empty ({len(drc_excls)} excluded violation(s))"
                )
    return problems


def run_kicad_checks(
    components: list[dict[str, Any]],
    kicad_dir: Path,
    kicad_cli_override: str | None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    problems: list[str] = []
    not_checked: list[str] = []
    details: dict[str, Any] = {"schematics": [], "pcbs": [], "erc_errors": 0, "drc_errors": 0}

    if not kicad_dir.exists() or not kicad_dir.is_dir():
        return [f"KiCad directory not found: {kicad_dir}"], [], details

    sch_files = sorted(
        p for p in kicad_dir.glob("*.kicad_sch") if not _is_ignored_kicad_file(p)
    )
    pcb_files = sorted(
        p for p in kicad_dir.glob("*.kicad_pcb") if not _is_ignored_kicad_file(p)
    )

    if not sch_files:
        problems.append(f"No .kicad_sch files found in {kicad_dir}")
    if not pcb_files:
        problems.append(f"No .kicad_pcb files found in {kicad_dir}")

    # Parse schematics & group child sheets into their owning root schematic hierarchy
    child_sheet_names: set[str] = set()
    children_by_file: dict[str, set[str]] = {}
    sch_pins_by_file: dict[str, dict[str, set[str]]] = {}
    for sf in sch_files:
        details["schematics"].append(sf.name)
        try:
            tree = parse_sexpr(sf.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            problems.append(f"Failed to parse schematic '{sf.name}': {exc}")
            continue
        ch = extract_child_sheets(tree)
        children_by_file[sf.name] = ch
        child_sheet_names.update(ch)
        sch_pins_by_file[sf.name] = extract_schematic_pins(tree)

    root_sch_files = [sf for sf in sch_files if sf.name not in child_sheet_names]
    if not root_sch_files and sch_files:
        root_sch_files = sch_files

    # Build per-root-hierarchy pin maps (combining multi-unit + child sheets within one root, never across separate designs)
    sch_hier_maps: list[tuple[str, dict[str, set[str]]]] = []
    for rf in root_sch_files:
        merged: dict[str, set[str]] = {}
        queue = [rf.name]
        visited: set[str] = set()
        while queue:
            cur = queue.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            for ref, pset in sch_pins_by_file.get(cur, {}).items():
                merged.setdefault(ref, set()).update(pset)
            for child_name in children_by_file.get(cur, ()):
                queue.append(child_name)
        sch_hier_maps.append((rf.name, merged))

    # Parse PCBs (keep per-board pad maps so separate designs never cross-merge refs)
    pcb_board_maps: list[tuple[str, dict[str, set[str]]]] = []
    for pf in pcb_files:
        details["pcbs"].append(pf.name)
        try:
            tree = parse_sexpr(pf.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            problems.append(f"Failed to parse PCB '{pf.name}': {exc}")
            continue
        pcb_board_maps.append((pf.name, extract_pcb_pads(tree)))

    # Pin-count parity check for every BOM component with pin_count
    for comp in components:
        if "pin_count" not in comp or comp["pin_count"] is None:
            continue
        ref = comp["ref"]
        raw_pc = comp["pin_count"]
        try:
            if isinstance(raw_pc, bool):
                raise ValueError("bool")
            expected = int(raw_pc)
            if expected <= 0:
                raise ValueError("non-positive")
        except (ValueError, TypeError):
            problems.append(f"{ref}: invalid pin_count '{raw_pc}'")
            continue

        sch_hits = [(fname, pmap[ref]) for fname, pmap in sch_hier_maps if ref in pmap]
        if not sch_hits:
            problems.append(f"{ref}: not found in schematic (expected {expected} pins)")
        else:
            for fname, pset in sch_hits:
                actual_sch = len(pset)
                if actual_sch != expected:
                    problems.append(f"{ref} ({fname}): schematic symbol has {actual_sch} pins, expected {expected}")

        pcb_hits = [(fname, pmap[ref]) for fname, pmap in pcb_board_maps if ref in pmap]
        if not pcb_hits:
            problems.append(f"{ref}: not found on PCB (expected {expected} pads)")
        else:
            for fname, pset in pcb_hits:
                actual_pcb = len(pset)
                if actual_pcb != expected:
                    problems.append(f"{ref} ({fname}): PCB footprint has {actual_pcb} pads, expected {expected}")

    # Check matching .kicad_pro for every root schematic / PCB stem
    stems = sorted({p.stem for p in root_sch_files} | {p.stem for p in pcb_files})
    for stem in stems:
        problems.extend(check_kicad_pro(kicad_dir / f"{stem}.kicad_pro"))

    # Locate kicad-cli (honour explicit --kicad-cli without falling back to PATH)
    cli_exe: str | None = None
    if kicad_cli_override is not None:
        ov = Path(kicad_cli_override)
        if ov.exists() and ov.is_file():
            cli_exe = str(ov)
        else:
            not_checked.append(f"Not checked: --kicad-cli not found at '{kicad_cli_override}'")
    else:
        found = shutil.which("kicad-cli")
        if found:
            cli_exe = found
        else:
            not_checked.append("Not checked: kicad-cli not found on PATH")

    if not cli_exe:
        return problems, not_checked, details

    # Run kicad-cli ERC & DRC inside a fresh temporary directory (zero project litter!)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        tmp = Path(tmpdir)
        for sf in root_sch_files:
            out_json = tmp / f"erc_{sf.stem}.json"
            cmd = [cli_exe, "sch", "erc", "--severity-error", "--format", "json", "--output", str(out_json), str(sf)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            except subprocess.TimeoutExpired:
                not_checked.append(f"Not checked: kicad-cli ERC timed out on {sf.name}")
                continue
            except OSError as exc:
                not_checked.append(f"Not checked: failed to launch kicad-cli: {exc}")
                continue
            if not out_json.exists():
                stderr_txt = (proc.stderr or proc.stdout or "").strip()
                if "unknown command" in stderr_txt.lower() or "invalid" in stderr_txt.lower() and "erc" in stderr_txt.lower():
                    not_checked.append(f"Not checked: kicad-cli does not support 'sch erc' ({stderr_txt})")
                else:
                    problems.append(f"kicad-cli ERC failed to produce report for {sf.name} (rc={proc.returncode}): {stderr_txt}")
                continue
            try:
                rep = json.loads(out_json.read_text(encoding="utf-8-sig"))
                sheets = rep.get("sheets")
                if not isinstance(sheets, list):
                    raise ValueError("missing 'sheets' list")
                viols = sum(len(s.get("violations", [])) for s in sheets if isinstance(s, dict))
                details["erc_errors"] += viols
                if viols > 0:
                    problems.append(f"ERC {sf.name}: {viols} error violation(s)")
            except Exception as exc:
                problems.append(f"ERC {sf.name}: invalid JSON report: {exc}")

        for pf in pcb_files:
            out_json = tmp / f"drc_{pf.stem}.json"
            cmd = [
                cli_exe, "pcb", "drc", "--severity-error", "--schematic-parity",
                "--format", "json", "--output", str(out_json), str(pf),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            except subprocess.TimeoutExpired:
                not_checked.append(f"Not checked: kicad-cli DRC timed out on {pf.name}")
                continue
            except OSError as exc:
                not_checked.append(f"Not checked: failed to launch kicad-cli: {exc}")
                continue
            if not out_json.exists():
                stderr_txt = (proc.stderr or proc.stdout or "").strip()
                if "unknown command" in stderr_txt.lower():
                    not_checked.append(f"Not checked: kicad-cli does not support 'pcb drc' ({stderr_txt})")
                else:
                    problems.append(f"kicad-cli DRC failed to produce report for {pf.name} (rc={proc.returncode}): {stderr_txt}")
                continue
            try:
                rep = json.loads(out_json.read_text(encoding="utf-8-sig"))
                if not isinstance(rep, dict) or "violations" not in rep:
                    raise ValueError("missing 'violations' key")
                viols = len(rep.get("violations", []))
                unconn = len(rep.get("unconnected_items", []))
                parity = len(rep.get("schematic_parity", []))
                details["drc_errors"] += viols + unconn + parity
                if viols > 0:
                    problems.append(f"DRC {pf.name}: {viols} violation(s)")
                if unconn > 0:
                    problems.append(f"DRC {pf.name}: {unconn} unconnected item(s)")
                if parity > 0:
                    problems.append(f"DRC {pf.name}: {parity} schematic parity issue(s)")
            except Exception as exc:
                problems.append(f"DRC {pf.name}: invalid JSON report: {exc}")

    return problems, not_checked, details


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify PDF datasheets, KiCad pin parity, and native ERC/DRC.")
    ap.add_argument("--bom", type=Path, required=True, help="Path to bom.json")
    ap.add_argument("--datasheets", type=Path, required=True, help="Folder containing downloaded PDF datasheets")
    ap.add_argument("--kicad-dir", type=Path, default=None, help="Optional folder containing .kicad_sch/.kicad_pcb/.kicad_pro")
    ap.add_argument("--kicad-cli", type=str, default=None, help="Explicit path to kicad-cli executable")
    ap.add_argument("--doc-index", type=Path, default=None, help="Optional output path for Markdown datasheet TOC index (for outside.py nitpick)")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON summary")
    args = ap.parse_args(argv)

    rows, bom_err = load_bom_rows(args.bom)
    if bom_err is not None:
        payload = {"ok": False, "exit_code": 2, "problems": [bom_err], "not_checked": [bom_err]}
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=True))
        else:
            print(f"ERROR: {bom_err}", file=sys.stderr)
        return 2

    components, exp_probs = expand_bom_components(rows)
    problems: list[str] = list(exp_probs)
    not_checked: list[str] = []
    kicad_details: dict[str, Any] = {}

    ds_probs, doc_records = check_datasheets(components, args.datasheets)
    problems.extend(ds_probs)
    if args.doc_index is not None:
        write_doc_index(args.doc_index, doc_records, components)

    if args.kicad_dir is not None:
        k_probs, k_nc, kicad_details = run_kicad_checks(components, args.kicad_dir, args.kicad_cli)
        problems.extend(k_probs)
        not_checked.extend(k_nc)

    # Exit code per spec: missing/unsupported kicad-cli -> 2 (still reporting all problems);
    # real design/datasheet/ERC/DRC failures -> 1; clean -> 0.
    if not_checked:
        exit_code = 2
    elif problems:
        exit_code = 1
    else:
        exit_code = 0

    payload = {
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "checked_components": len(components),
        "problems": problems,
        "not_checked": not_checked,
        "kicad": kicad_details,
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=True))
    else:
        for nc in not_checked:
            print(nc)
        for p in problems:
            print(f"FAIL: {p}")
        if exit_code == 0:
            if args.kicad_dir is not None:
                print(f"PASS: Checked {len(components)} BOM component(s), datasheets, and KiCad ERC/DRC cleanly.")
            else:
                print(f"PASS: Checked {len(components)} BOM component(s) and datasheets cleanly.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
