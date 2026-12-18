"""Lean local stub replacing retired custom MCP bridges."""
from __future__ import annotations
from typing import Any


class BridgeError(RuntimeError):
    pass


def listing(*_a: Any, **_kw: Any) -> list[Any]:
    return []


def auto_enabled(*_a: Any, **_kw: Any) -> bool:
    return False


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired MCP bridge 'mcp_bridges.{name}' is not included in the skill.")
    return _noop
