"""Typed records: pydantic when it's installed, and a small stand-in with the same names when it isn't.

The stand-in lets the packaged skill check plans on plain Python. It covers only what this project's models use: plain
types, Literal, optional values, lists, dicts, nested models, defaults, ge/le and field_validator. Non-goals: it is not a
general pydantic replacement, and it makes no JSON schemas, so calling a model still needs the real library.
"""
from __future__ import annotations

try:
    from pydantic import BaseModel, Field, ValidationError, field_validator
except ImportError:  # not installed, or a version too old to have these names
    from copy import deepcopy
    import types
    from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

    class ValidationError(ValueError):  # type: ignore[no-redef]
        pass

    _NOTHING = object()

    class _Field:
        def __init__(self, default: Any = _NOTHING, *, default_factory: Any = None, ge: float | None = None, le: float | None = None, **_about: Any) -> None:
            self.default, self.factory, self.ge, self.le = _NOTHING if default is ... else default, default_factory, ge, le

    def Field(default: Any = _NOTHING, **options: Any) -> Any:  # type: ignore[no-redef]  # noqa: N802
        return _Field(default, **options)

    def field_validator(*names: str) -> Any:  # type: ignore[no-redef]
        def mark(function: Any) -> Any:
            getattr(function, "__func__", function)._checks = names
            return function

        return mark

    def _fit(value: Any, kind: Any, where: str) -> Any:
        origin, args = get_origin(kind), get_args(kind)
        if kind is Any:
            return value
        if origin in (Union, types.UnionType):
            if value is None and type(None) in args:
                return None
            problems = []
            for option in (a for a in args if a is not type(None)):
                try:
                    return _fit(value, option, where)
                except ValidationError as exc:
                    problems.append(str(exc))
            raise ValidationError(problems[0])
        if origin is Literal:
            if any(value == a and type(value) is type(a) for a in args):
                return value
            raise ValidationError(f"{where}: must be one of {', '.join(map(str, args))}")
        if kind is list or origin is list:
            if not isinstance(value, (list, tuple)):
                raise ValidationError(f"{where}: must be a list")
            return [_fit(v, args[0], f"{where}.{i}") for i, v in enumerate(value)] if args else list(value)
        if kind is dict or origin is dict:
            if not isinstance(value, dict):
                raise ValidationError(f"{where}: must be an object")
            return {_fit(k, args[0], where): _fit(v, args[1], f"{where}.{k}") for k, v in value.items()} if args else dict(value)
        if isinstance(kind, type) and issubclass(kind, BaseModel):
            return value if isinstance(value, kind) else kind.model_validate(value, _where=f"{where}.")
        if kind in (int, float) and not isinstance(value, bool):
            try:
                number = float(value) if isinstance(value, (int, float, str)) else None
            except ValueError:
                number = None
            if number is not None and (kind is float or number.is_integer()):
                return number if kind is float else int(number)
        if kind in (str, bool) and isinstance(value, kind):
            return value
        raise ValidationError(f"{where}: must be {'text' if kind is str else getattr(kind, '__name__', kind)}")

    class BaseModel:  # type: ignore[no-redef]
        def __init__(self, **given: Any) -> None:
            self._fill(given, "")

        def _fill(self, given: dict[str, Any], prefix: str) -> None:
            checks = [f for c in type(self).__mro__ for f in vars(c).values() if hasattr(getattr(f, "__func__", f), "_checks")]
            for name, kind in get_type_hints(type(self)).items():
                declared = getattr(type(self), name, _NOTHING)
                rule = declared if isinstance(declared, _Field) else _Field(declared)
                if name in given:
                    value = _fit(given[name], kind, prefix + name)
                    if rule.ge is not None and value < rule.ge or rule.le is not None and value > rule.le:
                        raise ValidationError(f"{prefix}{name}: must be from {rule.ge} to {rule.le}")
                    for check in (c for c in checks if name in c.__func__._checks):
                        try:
                            value = check.__func__(type(self), value)
                        except ValidationError:
                            raise
                        except ValueError as exc:
                            raise ValidationError(f"{prefix}{name}: {exc}") from exc
                elif rule.factory:
                    value = rule.factory()
                elif rule.default is not _NOTHING:
                    value = deepcopy(rule.default)
                else:
                    raise ValidationError(f"{prefix}{name}: is missing")
                setattr(self, name, value)

        @classmethod
        def model_validate(cls, given: Any, _where: str = "") -> Any:
            if isinstance(given, cls):
                return given
            if not isinstance(given, dict):
                raise ValidationError(f"{_where.rstrip('.') or cls.__name__}: must be an object")
            made = cls.__new__(cls)
            made._fill(given, _where)
            return made

        def model_dump(self, exclude: Any = ()) -> dict[str, Any]:
            def plain(v: Any) -> Any:
                return v.model_dump() if isinstance(v, BaseModel) else [plain(x) for x in v] if isinstance(v, list) else {k: plain(x) for k, x in v.items()} if isinstance(v, dict) else v

            return {k: plain(v) for k, v in vars(self).items() if k not in exclude}

__all__ = ["BaseModel", "Field", "ValidationError", "field_validator"]
