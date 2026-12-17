"""One driver per project: a lease file that says which process is running Headquarters' loop.

Code enforces it: Mission Control's server, the CLI and the MCP server all call hq.advance, and before this two of them
could drive one project at once (double spend, nobody sees it). The process holding the lease drives; another caller
either waits for that run to end or returns straight away. A lease whose process has died, or that hasn't been
refreshed for STALE_SECONDS, is taken over. Non-goal: it is not a lock on the ledger (the ledger has its own).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

STALE_SECONDS = 15 * 60  # a step (a long firmware write) can run several minutes; the holder refreshes between steps
_DRIVING: set[str] = set()  # projects this process is driving right now, so a second loop in the same process waits too


def _path(root: Path) -> Path:
    return Path(root) / ".cache" / "drive.lease"


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":  # os.kill(pid, 0) would send CTRL+C on Windows
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def holder(root: Path) -> dict[str, Any] | None:
    """The live process driving this project, or None."""
    try:
        data = json.loads(_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not _alive(int(data.get("pid", 0))) or time.time() - float(data.get("at", 0)) > STALE_SECONDS:
        return None
    return data


def acquire(root: Path, who: str) -> bool:
    """Takes the lease if nobody live holds it. Returns whether this process now drives. Creating the file is atomic
    (exclusive create), so two processes starting together can't both win."""
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = str(Path(root).resolve())
    if key in _DRIVING:
        return False
    if path.exists() and holder(root) is None:  # its process died or it went stale: clear it, then race fairly for it
        try:
            path.unlink()
        except OSError:
            pass
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"pid": os.getpid(), "who": who, "at": time.time(), "since": time.time()}))
    _DRIVING.add(key)
    return True


def refresh(root: Path, who: str) -> None:
    current = holder(root)
    if current and int(current.get("pid", 0)) == os.getpid():
        path = _path(root)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({**current, "who": who, "at": time.time()}), encoding="utf-8")
        os.replace(tmp, path)


def driving_here(root: Path) -> bool:
    return str(Path(root).resolve()) in _DRIVING


def release(root: Path) -> None:
    _DRIVING.discard(str(Path(root).resolve()))
    current = holder(root)
    if current and int(current.get("pid", 0)) == os.getpid():
        try:
            _path(root).unlink()
        except OSError:
            pass
