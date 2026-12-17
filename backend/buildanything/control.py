"""Shows that a check can fail: runs it on a copy of the covered files, then again on copies with one deliberate mistake each.

Code enforces the order: the copy must pass first, each mistake must be one exact edit in a covered file, and only a check
that then fails counts as catching it. A mistake that gets through stays on record until a later check catches it or the
author says why it does no harm. The original words stay in the copy as a comment, so a check that only searches the code
for text is not mistaken for one that runs it. The project's own files are never touched. Non-goal: it can't tell whether the mistakes
chosen are likely ones; that is for the reviewer to judge.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import evidence


ENOUGH = 3  # One planted mistake proves little: a check can catch the one its author thought of and miss the rest.
SLIPPED = "The check still passes with the mistake in place, so it can't catch it."
TEXT_ONLY = "The check only looks for text in the code: it passes once the original words are back as a comment, though the code is still broken. Make it run the program and look at what comes out."
NOTE = {**dict.fromkeys((".py", ".sh", ".rb"), "# {}"), ".html": "<!-- {} -->", ".htm": "<!-- {} -->",
        **dict.fromkeys((".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".c", ".h", ".cpp", ".hpp", ".cc", ".ino", ".java", ".kt", ".go", ".rs", ".cs", ".swift"), "// {}")}


class ControlError(ValueError):
    pass


def prepare(root: Path, command: list[str], files: list[str], mistake: Any) -> dict[str, str]:
    """The mistake as {file, old, new}, checked before anything runs."""
    base = Path(root).resolve()
    if not isinstance(mistake, dict) or not all(isinstance(mistake.get(k), str) for k in ("file", "old", "new")):
        raise ControlError('mistake must be {"file": "...", "old": "exact text", "new": "broken text"}.')
    target = (base / mistake["file"]).resolve()
    if target not in {p.resolve() for rel in files for p in evidence.covered(base, rel)}:
        raise ControlError(f"{mistake['file']} isn't one of the files this check covers. List it in files.")
    text = target.read_text(encoding="utf-8")
    if not mistake["old"] or text.count(mistake["old"]) != 1:
        raise ControlError(f"The old text must appear exactly once in {mistake['file']}; it appears {text.count(mistake['old']) if mistake['old'] else 0} times.")
    if mistake["old"] == mistake["new"]:
        raise ControlError("The mistake changes nothing.")
    if target.suffix == ".py":
        try:
            compile(text.replace(mistake["old"], mistake["new"]), mistake["file"], "exec")
        except SyntaxError as exc:
            raise ControlError("The mistake only breaks the syntax, which any check would notice. Change what the code does instead.") from exc
    for part in command[1:]:
        if str(base).replace("\\", "/").lower() in part.replace("\\", "/").lower():
            raise ControlError(f"{part[:120]} points at the real project, so a broken copy can't be tested. Use a path relative to cwd_rel.")
    return {"file": target.relative_to(base).as_posix(), "old": mistake["old"], "new": mistake["new"]}


def _run(command: list[str], folder: Path, timeout_s: int) -> tuple[int | None, str]:
    try:
        # No cached bytecode: a same-length edit within one second would otherwise run the old code
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace", timeout=timeout_s, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return done.returncode, f"{done.stdout or ''}\n{done.stderr or ''}"
    except (subprocess.TimeoutExpired, OSError):
        return None, ""


def _as_comment(suffix: str, old: str) -> str:
    """The original words as comment lines for the end of the file, or nothing where that could change what the file does."""
    form = NOTE.get(suffix.lower())
    if not form or (form.startswith("<") and any(x in old.lower() for x in ("--", "<script", "</script"))):
        return ""
    return "".join("\n" + form.replace("{}", line) for line in old.splitlines()) + "\n"


def catches(root: Path, command: list[str], cwd_rel: str, files: list[str], mistakes: list[dict[str, str]], timeout_s: int, fails_with: str = "") -> dict[str, Any]:
    """{caught, why, tries: [{file, old, new, caught, why}]}. caught means every mistake was. fails_with is text the check
    prints when it really fails; without it, a broken copy that doesn't compile would look like a caught mistake."""
    base = Path(root).resolve()
    tries: list[dict[str, Any]] = []
    for mistake in [None, *mistakes]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            copy = Path(tmp) / "copy"
            folder = copy / cwd_rel
            folder.mkdir(parents=True)
            for rel in files:
                for path in evidence.covered(base, rel):
                    place = copy / path.relative_to(base)
                    place.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, place)
            if mistake is None:
                if _run(command, folder, timeout_s)[0] != 0:
                    return {"caught": False, "tries": [], "why": "The check doesn't pass on a copy holding only the files it lists, so it relies on something not listed in files."}
                continue
            broken = copy / mistake["file"]
            with open(broken, encoding="utf-8", newline="") as f:
                text = f.read()
            if text.count(mistake["old"]) != 1:  # the edit spans lines and this file uses Windows line endings
                text = text.replace("\r\n", "\n")
            wrong, comment = text.replace(mistake["old"], mistake["new"]), _as_comment(broken.suffix, mistake["old"])
            with open(broken, "w", encoding="utf-8", newline="") as f:
                f.write(wrong + comment)
            code, said = _run(command, folder, timeout_s)
            fooled = False
            if code == 0 and comment:
                with open(broken, "w", encoding="utf-8", newline="") as f:
                    f.write(wrong)
                fooled = _run(command, folder, timeout_s)[0] not in (0, None)
            if code is None:
                caught, why = False, "The check didn't finish on the broken copy."
            elif code == 0:
                caught, why = False, TEXT_ONLY if fooled else SLIPPED
            elif fails_with and fails_with not in said:
                caught, why = False, f"It stopped without printing {fails_with!r}, so the broken copy may not even have been built: {said.strip()[-200:]}"
            else:
                caught, why = True, "The check passes on the real code and fails with the mistake in place."
            tries.append({"file": mistake["file"], "old": mistake["old"][:300], "new": mistake["new"][:300], "caught": caught, "why": why})
    missed = [t for t in tries if not t["caught"]]
    return {"caught": not missed, "tries": tries,
            "why": f"Caught all {len(tries)} planted mistakes." if not missed else f"Missed {len(missed)} of {len(tries)} planted mistakes."}


def check(root: Path, p: dict[str, Any]) -> dict[str, Any]:
    """The same test of a check for work that keeps no project record. Nothing is stored."""
    command, files, mistakes = p.get("command"), p.get("files"), p.get("mistakes")
    if not all(isinstance(x, list) and x for x in (command, files, mistakes)) or not all(isinstance(x, str) for x in [*command, *files]):
        raise ControlError("Give command, files and mistakes, each as a list.")
    base = Path(root).resolve()
    folder = (base / str(p.get("cwd_rel") or ".")).resolve()
    for place in [folder, *(base / f for f in files)]:
        if not place.resolve().is_relative_to(base) or not place.exists():
            raise ControlError(f"{place} isn't in {base}.")
    found = catches(base, command, folder.relative_to(base).as_posix(), files, [prepare(base, command, files, m) for m in mistakes], int(p.get("timeout_s") or 120), str(p.get("fails_with") or ""))
    return {**found, "missed": [t for t in found["tries"] if not t["caught"]]}


def tries(event: dict[str, Any]) -> list[dict[str, Any]]:
    """The planted mistakes in one recorded check. Older checks held one each."""
    found = event["data"].get("control") or {}
    return found["tries"] if "tries" in found else [found] if found.get("file") else []


def slipped(root: Path, events: list[dict[str, Any]], listed: set[str]) -> list[dict[str, Any]]:
    """Mistakes in these files or folders that some check missed and no later one caught. One whose code is gone no longer matters."""
    base = Path(root).resolve()
    files = {p.resolve().relative_to(base).as_posix() for rel in listed if (base / rel).exists() for p in evidence.covered(base, rel)}
    open_ones: dict[tuple[str, str, str], dict[str, Any]] = {}
    for event in events:
        for t in tries(event) if event["kind"] == "cobuilder.test_result" else []:
            name = (t["file"], t["old"], t["new"])
            if t["caught"]:
                open_ones.pop(name, None)
            elif t["why"] in (SLIPPED, TEXT_ONLY) and t["file"] in files:
                open_ones[name] = t
    out = []
    for (file, old, _new), t in open_ones.items():
        path = base / file
        if path.is_file() and old in path.read_text(encoding="utf-8", errors="replace"):
            out.append(t)
    return out
