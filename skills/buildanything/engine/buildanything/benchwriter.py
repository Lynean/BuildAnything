"""Stub for retired inner-LLM benchwriter (external-AI mode only)."""
from __future__ import annotations
from typing import Any

def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM module 'benchwriter.{name}' is not included in the skill.")
    return _noop
