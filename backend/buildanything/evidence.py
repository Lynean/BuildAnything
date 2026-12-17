"""Ties a check's result to the exact versions it ran on, so an old pass can't certify code that changed afterwards.

Code enforces all of it: each check stores a short digest per group of project items (one board's code, parts, connections),
plus one per file or folder the check says it covers. Citing the check later compares those digests with the project now.
A check with no digests is never counted as current. Non-goal: judging whether the check tests the right thing.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from .ledger import Ledger

SKIP = {".pio", "node_modules", "__pycache__", ".git", ".venv", ".cache", ".pytest_cache", "ledger", ".buildanything", "build", "dist"}
MAX_FILES = 2000  # a wider claim than this is too broad to mean anything, and too slow to keep checking


class EvidenceError(ValueError):
    pass


def _group(node: str) -> str:
    kind, name = node.split(":", 1)
    return f"block:{name.split('/', 1)[0]}" if kind == "block" else kind


def groups(fingerprints: dict[str, str]) -> dict[str, str]:
    """One digest per group, small enough to store with every check. Requirements are left out: rewording is handled on the test."""
    members: dict[str, list[str]] = {}
    for node, fingerprint in fingerprints.items():
        if not node.startswith("requirement:"):
            members.setdefault(_group(node), []).append(f"{node}={fingerprint}")
    return {g: hashlib.sha256("\n".join(sorted(m)).encode("utf-8")).hexdigest()[:16] for g, m in sorted(members.items())}


def stamp(ledger: Ledger) -> dict[str, str] | None:
    """What the project looks like now. None if it can't be worked out; the check is still kept, it just can't back a result."""
    from . import depgraph

    try:
        return groups(depgraph.build(ledger).fingerprints)
    except Exception:  # noqa: BLE001 - a check's own result must never be lost over this
        return None


def covered(root: Path, rel: str) -> list[Path]:
    """The files behind one covered path: the file itself, or everything in the folder except build output."""
    base = Path(root).resolve()
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise EvidenceError(f"That path is outside the project: {rel}")
    if target.is_file():
        return [target]
    out: list[Path] = []
    for path, dirs, names in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        out += [Path(path) / n for n in sorted(names) if not n.endswith((".pyc", ".log"))]
        if len(out) > MAX_FILES:
            raise EvidenceError(f"{rel} holds more than {MAX_FILES} files. List the folder or files this check really covers.")
    return out


def digest(root: Path, rel: str) -> str:
    """Changes when any covered file is edited, added, renamed or removed. A missing path gives an empty digest."""
    base = Path(root).resolve()
    files = covered(base, rel)
    if not files:
        return ""
    h = hashlib.sha256()
    for path in files:
        data = path.read_bytes()
        h.update(f"{path.relative_to(base).as_posix()}:{len(data)}:".encode())
        h.update(data)
    return h.hexdigest()[:16]


def digests(root: Path, rels: list[str]) -> dict[str, str]:
    base = Path(root).resolve()
    out: dict[str, str] = {}
    for raw in rels:
        text = str(raw).strip()
        if not text:
            continue
        target = (base / text).resolve()
        if target != base and base not in target.parents:
            raise EvidenceError(f"That path is outside the project: {raw}")
        rel = target.relative_to(base).as_posix()
        out[rel] = digest(base, rel)
        if not out[rel]:
            raise EvidenceError(f"There's nothing to check at: {raw}")
    return out


def changed_files(root: Path, before: dict[str, str]) -> list[str]:
    out = []
    for rel, old in before.items():
        try:
            same = digest(root, rel) == old
        except (EvidenceError, OSError):
            same = False
        if not same:
            out.append(rel)
    return sorted(out)


def why_old(ledger: Ledger, event: dict[str, Any], nodes: set[str]) -> str | None:
    """Why this check no longer speaks for the project, or None if everything it and the test rely on is unchanged."""
    from . import depgraph

    data = event["data"]
    then = data.get("versions")
    if then is None:
        return "that check didn't record which versions it ran on"
    moved = changed_files(ledger.root, data.get("file_versions") or {})
    now = groups(depgraph.build(ledger).fingerprints)
    wanted = {_group(n) for n in nodes if not n.startswith("requirement:")}
    wanted |= {g for g in then if g.startswith("block:") and g not in now}  # code that was deleted since
    moved += sorted(g.replace("block:", "code in ") for g in wanted if then.get(g) != now.get(g))
    return f"changed since that check ran: {', '.join(moved)}" if moved else None


def watched(ledger: Ledger) -> list[str]:
    """Every path a recorded result covers, so remembered answers are worked out again when one changes."""
    return sorted({rel for e in ledger.events() if e["kind"] == "test.result" for rel in (e["data"].get("file_versions") or {})})
