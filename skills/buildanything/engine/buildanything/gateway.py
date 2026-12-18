"""Local-only stub replacing the retired OpenAI/inner-LLM gateway.

The BuildAnything skill runs in external-AI mode only ($0.00 inner-LLM spend).
Any attempt to invoke a paid inner-LLM model call raises an explicit error.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Price:
    input_per_m: float = 0.0
    output_per_m: float = 0.0


@dataclass(frozen=True)
class PdfPage:
    page: int
    text: str = ""
    image_b64: str = ""


PRICES: dict[str, Price] = {}


class MissingProviderKey(RuntimeError):
    pass


class SpendLimitReached(RuntimeError):
    pass


class ModelProvider:
    pass


class OpenAIProviderAdapter(ModelProvider):
    def __init__(self, *_a: Any, **_kw: Any) -> None:
        pass


class Gateway:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.spend_usd = 0.0
        self.total_requests = 0

    def telemetry(self) -> dict[str, Any]:
        return {"spendByArea": {}, "totalRequests": 0, "cacheHitRate": 0.0, "lastRun": None}

    def __getattr__(self, name: str) -> Any:
        def _blocked(*_a: Any, **_kw: Any) -> Any:
            raise RuntimeError(
                f"Inner-LLM autopilot ('gateway.{name}') was removed; use your external AI agent instead."
            )
        return _blocked
