"""Outside libraries that only some features need, loaded the first time one is used.

Record keeping, proof checking and the state page must start on plain Python with nothing installed, because the packaged
skill ships without these libraries. A missing one is reported in plain words when a feature asks for it. Non-goals: it
installs nothing.
"""
from __future__ import annotations

import importlib
from typing import Any


class MissingLibrary(ImportError):
    pass


class _Later:
    def __init__(self, name: str, install: str) -> None:
        self._name, self._install = name, install

    def __getattr__(self, item: str) -> Any:
        if item.startswith("__"):
            raise AttributeError(item)
        try:
            return getattr(importlib.import_module(self._name), item)
        except ModuleNotFoundError as exc:
            raise MissingLibrary(f"This needs the Python library {self._install}, which isn't installed here.") from exc


def later(name: str, install: str = "") -> Any:
    """Stands in for `import name` without loading it yet."""
    return _Later(name, install or name.split(".")[0])
