"""Stub for retired inner-LLM agents (external-AI mode only)."""
from __future__ import annotations
import re
from typing import Any


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", str(text).lower())).strip()


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM module 'agents.{name}' is not included in the skill.")
    return _noop
