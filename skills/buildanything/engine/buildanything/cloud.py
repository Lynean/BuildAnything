"""Stub for retired cloud store (not used by the local skill)."""
from __future__ import annotations
from typing import Any


class Store:
    def __init__(self, *_a: Any, **_kw: Any) -> None:
        pass

    def list_connections(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []

    def requests(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []

    def list_all(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []

    def trusts(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []

    def connections(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []

    def listing(self, *_a: Any, **_kw: Any) -> list[Any]:
        return []


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired backend module 'cloud.{name}' is not included in the skill.")
    return _noop
