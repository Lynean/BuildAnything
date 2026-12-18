"""Lean local stub replacing the retired 64KB inner-LLM firmware generator."""
from __future__ import annotations
from pathlib import Path
from typing import Any


def devices(root: Path | str) -> list[str]:
    fw = Path(root) / "firmware"
    if not fw.is_dir():
        return []
    return sorted(p.name for p in fw.iterdir() if p.is_dir() and not p.name.startswith("."))


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM module 'firmware.{name}' is not included in the skill.")
    return _noop
