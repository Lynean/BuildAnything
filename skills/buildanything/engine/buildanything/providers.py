"""Stub for retired inner-LLM provider registry (external-AI mode only)."""
from __future__ import annotations
from typing import Any


class KeyringStore:
    def __init__(self, *_a: Any, **_kw: Any) -> None:
        self._data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def set(self, key: str, value: str) -> None:
        self._data[key] = value

    def delete(self, key: str) -> None:
        self._data.pop(key, None)


def __getattr__(name: str) -> Any:
    def _noop(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"Retired inner-LLM module 'providers.{name}' is not included in the skill.")
    return _noop
