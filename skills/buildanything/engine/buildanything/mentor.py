"""Stub for retired inner-LLM mentor (external-AI mode only)."""
from __future__ import annotations
from typing import Any


def config(*_a: Any, **_kw: Any) -> dict[str, Any]:
    return {"enabled": False, "mode": "disabled"}


def summary(*_a: Any, **_kw: Any) -> dict[str, Any]:
    return {"enabled": False, "entries": []}


def schedule_for_event(*_a: Any, **_kw: Any) -> None:
    return None


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM module 'mentor.{name}' is not included in the skill.")
    return _noop
