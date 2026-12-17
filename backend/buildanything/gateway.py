"""Model gateway: runs agents through the OpenAI Agents SDK and enforces the spending limit."""
from __future__ import annotations

import base64
import functools
import inspect
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol, Sequence, TypeVar

from . import jobs
from .agent_specs import SPECS, render_input, system_prompt
from .ledger import Actor, Ledger
from .providers import KeyringStore, SecretStore, find_key

T = TypeVar("T")


def _sdk() -> Any:
    """OpenAI's agent library, loaded on the first model call. It takes seconds to load, and most commands never call a model."""
    import agents

    return agents


def web_search_tool() -> Any:
    return _sdk().WebSearchTool()


class SpendLimitReached(Exception):
    pass


class TurnLimitReached(SpendLimitReached):
    """An agent used all the turns one job allows. Its work so far is kept; the job ends unfinished, not broken."""

    def __init__(self, message: str = "This run stopped after too many steps.", *, trace: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.trace: list[dict[str, Any]] = list(trace or [])


class LoopDetected(TurnLimitReached):
    """An agent repeated the exact same failing tool call too many times."""


class MissingProviderKey(Exception):
    pass


@dataclass(frozen=True)
class Price:
    input: float
    cached: float
    cache_write: float
    output: float


# USD per 1M tokens. Read from OpenAI's pricing page on 2026-11-08.
PRICES: dict[str, Price] = {
    "gpt-6-luna": Price(0.10, 0.01, 0.125, 0.50),
    "gpt-6.1-terra": Price(1.00, 0.05, 1.25, 5.00),
    "gpt-6.1-sol": Price(2.00, 0.10, 2.50, 10.00),
}

OPENAI_TIERS = {"Fast": "gpt-6-luna", "Standard": "gpt-6.1-terra", "Deep": "gpt-6.1-sol"}
EFFORT = {"Fast": "low", "Standard": "medium", "Deep": "high"}
WEB_SEARCH_USD = 0.01  # $10 per 1,000 calls, from OpenAI's pricing page on 2026-11-09. Search content is billed as tokens.


@dataclass(frozen=True)
class PdfPage:
    """A PDF attachment, either in a request or returned by a tool."""

    data: bytes
    filename: str = "page.pdf"
    text: str = ""

    def data_url(self) -> str:
        return "data:application/pdf;base64," + base64.b64encode(self.data).decode("ascii")


@dataclass(frozen=True)
class Photo:
    """A picture a person attached to a message."""

    data_url: str


@dataclass(frozen=True)
class ToolDef:
    """A tool whose JSON schema is already known, such as one from an MCP server."""

    name: str
    description: str
    schema: dict[str, Any]
    function: Callable[..., Awaitable[Any]]


class ModelProvider(Protocol):
    def resolve(self, tier: str) -> tuple[Any, str, dict[str, Any]]:
        """Return the model, its price-table name, and run options for a tier."""


class OpenAIProviderAdapter:
    def __init__(self, store: SecretStore | None = None, tiers: dict[str, str] | None = None):
        self.store = store or KeyringStore()
        self.tiers = tiers or OPENAI_TIERS

    def resolve(self, tier: str) -> tuple[Any, str, dict[str, Any]]:
        key, _source = find_key(self.store, "OPENAI_API_KEY")
        if not key:
            raise MissingProviderKey("Add an OpenAI API key under Connectors.")
        _sdk().set_tracing_export_api_key(key)
        name = self.tiers[tier]
        return name, name, {"effort": EFFORT[tier], "provider": _sdk().OpenAIProvider(api_key=key, use_responses=True), "trace": True}


def cost_usd(price: Price, usage: Any) -> float:
    details = getattr(usage, "input_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    written = getattr(details, "cache_write_tokens", 0) or 0
    plain = max(usage.input_tokens - cached - written, 0)
    return (plain * price.input + cached * price.cached + written * price.cache_write + usage.output_tokens * price.output) / 1e6


@functools.cache
def _budget_hooks() -> type:
    """_Budget with the library's do-nothing defaults for the events it doesn't handle."""
    class _BudgetHooks(_Budget, _sdk().RunHooks):
        pass

    return _BudgetHooks


_IN_FLIGHT: dict[str, list["_Budget"]] = {}  # Runs side by side can't see each other's spending until they finish.


def _unrecorded(ledger: Ledger, leaving_out: Any = None) -> float:
    return sum(b.cost() for b in _IN_FLIGHT.get(str(ledger.root), []) if b is not leaving_out)


# A driver's per-round cap (advance with max_usd), by project folder: every model call stops at it, not only the steps between calls.
_round_ceilings: dict[str, float] = {}


def set_round_ceiling(root: Any, spent_usd: float | None) -> None:
    """Calls for this project stop once its total spend would pass spent_usd; None lifts the cap."""
    if spent_usd is None:
        _round_ceilings.pop(str(root), None)
    else:
        _round_ceilings[str(root)] = spent_usd


def _limit(ledger: Ledger, state: Any) -> float:
    """The lower of the project's spending limit and the running round's cap."""
    return min(state.limit_usd, _round_ceilings.get(str(ledger.root), float("inf")))


class _Budget:
    """Checks the money after every model call, tracks a compact tool trace, and guards against repeated failing loops."""

    def __init__(self, price: Price, ledger: Ledger, spec: Any = None, live: Any = None, request_limit: int = 8):
        self.price, self.ledger, self.spec, self.live = price, ledger, spec, live
        self.request_limit = request_limit
        self.usage: Any = None
        self.searches = 0
        self.turns = 0
        self.trace: list[dict[str, Any]] = []
        self._fail_counts: dict[str, int] = {}
        self._last_fail_sig = ""
        self._consecutive_fails = 0

    async def on_llm_start(self, context, agent, system_prompt, input_items) -> None:
        if self.live:
            jobs.note(self.live, "Thinking")

    async def on_tool_start(self, context, agent, tool) -> None:
        if self.live:
            jobs.note(self.live, _for_person(self.spec.tools.get(tool.name, tool.name.replace("_", " ").capitalize())))

    def cost(self) -> float:
        return (cost_usd(self.price, self.usage) if self.usage is not None else 0) + self.searches * WEB_SEARCH_USD

    def record_tool_outcome(self, name: str, args: dict[str, Any], raw: Any) -> str:
        """Record tool result into trace, detect failing loops, and return optional harness guidance."""
        is_error = (
            (isinstance(raw, dict) and (bool(raw.get("error")) or raw.get("ok") is False))
            or (isinstance(raw, str) and raw.startswith(("Error", "Couldn't", "Not ", "No single ", "There's no ")))
        )
        args_preview = ", ".join(
            f"{k}={str(v)[:60]}" for k, v in args.items() if k not in ("content", "html", "script", "code", "old_text", "new_text")
        )[:180]
        if isinstance(raw, dict):
            preview = str(raw.get("error") or raw.get("status") or raw.get("saved") or raw.get("written") or raw.get("output") or "")[:200]
        elif isinstance(raw, str):
            preview = raw[:200]
        else:
            preview = type(raw).__name__
        self.trace.append({"tool": name, "args": args_preview, "ok": not is_error, "preview": preview})
        if len(self.trace) > 25:
            self.trace = self.trace[-25:]

        hints: list[str] = []
        sig = f"{name}:{json.dumps(args, sort_keys=True, default=str)[:400]}"
        if is_error:
            self._fail_counts[sig] = self._fail_counts.get(sig, 0) + 1
            if sig == self._last_fail_sig:
                self._consecutive_fails += 1
            else:
                self._last_fail_sig = sig
                self._consecutive_fails = 1
            if self._consecutive_fails >= 4 or self._fail_counts[sig] >= 4:
                raise LoopDetected(
                    f"Stopped after repeating the same failing tool call ({name}) {self._fail_counts[sig]} times.",
                    trace=self.trace,
                )
            if self._consecutive_fails >= 2 or self._fail_counts[sig] >= 3:
                hints.append(
                    "[Harness: You already ran this exact tool call and it failed. "
                    "Change your approach, inspect the file or state first, or report PARTIAL/BLOCKED.]"
                )
        else:
            self._consecutive_fails = 0
            self._last_fail_sig = ""

        if self.request_limit >= 4 and self.turns >= self.request_limit - 2:
            left = max(1, self.request_limit - self.turns)
            hints.append(
                f"[Harness: {left} turn(s) remaining in this job. Stop starting new tool calls and return "
                "your structured Report now, marking any unfinished work as PARTIAL.]"
            )
        return "\n".join(hints)

    async def on_llm_end(self, context, agent, response) -> None:
        self.turns += 1
        self.usage = context.usage
        if self.live:
            _trail(self.live, self.spec, response)
        self.searches += sum(1 for item in response.output if getattr(item, "type", "") == "web_search_call")
        state = self.ledger.state()  # Re-read, because a request to another department spends too.
        if self.cost() + _unrecorded(self.ledger, self) > _limit(self.ledger, state) - state.spent_usd:
            raise SpendLimitReached("This run stopped because it would exceed the project's limit." if _limit(self.ledger, state) >= state.limit_usd else "This run stopped at the round's spending cap.")


def _trail(live: Any, spec: Any, response: Any) -> None:
    """Keeps what the person may want to see of a model turn: its reasoning summary, the tools it called and with what, and what it said."""
    for item in getattr(response, "output", []) or []:
        kind = getattr(item, "type", "")
        if kind == "reasoning":
            for part in getattr(item, "summary", []) or []:
                jobs.step(live, "thought", getattr(part, "text", "") or "")
        elif kind == "function_call":
            name = getattr(item, "name", "")
            label = (spec.tools.get(name) if spec else None) or name.replace("_", " ").capitalize()
            try:
                args = json.loads(getattr(item, "arguments", "") or "{}")
                shown = ", ".join(f"{k}: {str(v)[:120]}" for k, v in args.items() if k not in ("content", "html", "script", "code"))[:300]
            except ValueError:
                shown = ""
            jobs.step(live, "tool", f"{_for_person(label).rstrip('.')}" + (f" ({shown})" if shown else ""))
        elif kind == "web_search_call":
            query = getattr(getattr(item, "action", None), "query", "") or ""
            jobs.step(live, "tool", f"Searched the web{': ' + query if query else ''}")
        elif kind == "message":
            text = " ".join(getattr(c, "text", "") for c in getattr(item, "content", []) or [])
            jobs.step(live, "said", text[:600])


def _tool_result(result: Any) -> Any:
    if isinstance(result, Photo):
        return [{"type": "image", "image_url": result.data_url, "detail": "high"}]
    if isinstance(result, list) and any(isinstance(item, Photo) for item in result):  # a picture a tool looked at, with its caption
        return [{"type": "image", "image_url": item.data_url, "detail": "high"} if isinstance(item, Photo) else {"type": "text", "text": str(item)} for item in result]
    if isinstance(result, PdfPage):
        return [{"type": "text", "text": result.text}, {"type": "file", "file_data": result.data_url(), "filename": result.filename}]
    if isinstance(result, (dict, list)):
        return json.dumps(result, ensure_ascii=False, default=str)
    return result


def _attach_hint(formatted: Any, hint: str) -> Any:
    if not hint:
        return formatted
    if isinstance(formatted, str):
        return f"{formatted}\n{hint}"
    return formatted


def _stop_in(error: BaseException | None) -> "SpendLimitReached | None":
    """The spend cap, turn limit or loop stop behind an error, even when the SDK or a nested agent's tool has wrapped it."""
    seen = 0
    while error is not None and seen < 10:
        if isinstance(error, SpendLimitReached):
            return error
        error, seen = error.__cause__ or error.__context__, seen + 1
    return None


def _tool_failure(_context: Any, error: Exception) -> str:
    """A crashed tool tells the agent what went wrong, so it can report the real cause instead of a bare "error occurred"."""
    import logging
    import traceback

    logging.getLogger("buildanything.tools").error("Tool crashed: %s","".join(traceback.format_exception(error)))
    where = traceback.extract_tb(error.__traceback__)[-1] if error.__traceback__ else None
    at = f" (at {Path(where.filename).name}:{where.lineno})" if where else ""
    return f"The tool crashed with {type(error).__name__}: {str(error)[:400]}{at}. This is a bug in the tool, not in your input; report it with this message if retrying doesn't help."


def _crash_reporter(budget: "_Budget | None", tool_name: str) -> Callable[[Any, Exception], str]:
    """The agent hears what crashed, and the ledger keeps it, so the Activity Stream shows it on the call that hit it."""
    def report(context: Any, error: Exception) -> str:
        stop = _stop_in(error)
        if stop is not None:  # a spend cap, turn limit or detected loop ends the run; told to the agent as a "crash", it retried
            raise stop
        message = _tool_failure(context, error)
        if budget is not None and getattr(budget, "ledger", None) is not None:
            spec = getattr(budget, "spec", None)
            try:
                budget.ledger.append(Actor.system("gateway"), "tool.crashed", tool=tool_name, area=getattr(spec, "area", ""),
                                     agent=getattr(spec, "name", "") or getattr(spec, "title", ""), error=message[:600])
            except Exception:  # noqa: BLE001 - recording the crash must never become a second crash
                pass
        return message
    return report


def _sdk_tool(tool: Any, budget: _Budget | None = None) -> Any:
    if isinstance(tool, _sdk().WebSearchTool):
        return tool
    if isinstance(tool, ToolDef):
        async def invoke(_context: Any, arguments: str) -> Any:
            kwargs = json.loads(arguments) if arguments else {}
            raw = await tool.function(**kwargs)
            hint = budget.record_tool_outcome(tool.name, kwargs, raw) if budget else ""
            return _attach_hint(_tool_result(raw), hint)

        async def guarded(context: Any, arguments: str) -> Any:
            try:
                return await invoke(context, arguments)
            except Exception as exc:  # FunctionTool has no failure_error_function of its own
                return _crash_reporter(budget, tool.name)(context, exc)

        return _sdk().FunctionTool(name=tool.name, description=tool.description, params_json_schema=tool.schema, on_invoke_tool=guarded, strict_json_schema=False)
    tool_name = getattr(tool, "__name__", "tool")
    if inspect.iscoroutinefunction(tool):
        @functools.wraps(tool)
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            raw = await tool(*args, **kwargs)
            hint = budget.record_tool_outcome(tool_name, kwargs, raw) if budget else ""
            return _attach_hint(_tool_result(raw), hint)
    else:
        @functools.wraps(tool)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            raw = tool(*args, **kwargs)
            hint = budget.record_tool_outcome(tool_name, kwargs, raw) if budget else ""
            return _attach_hint(_tool_result(raw), hint)
    return _sdk().function_tool(wrapped, failure_error_function=_crash_reporter(budget, tool_name))


def _output_schema(output_type: Any) -> Any:
    if output_type is str:
        return None
    try:
        return _sdk().AgentOutputSchema(output_type, strict_json_schema=True)
    except _sdk().exceptions.UserError:
        return _sdk().AgentOutputSchema(output_type, strict_json_schema=False)


class Gateway:
    def __init__(self, ledger: Ledger, provider: ModelProvider, prices: dict[str, Price] | None = None):
        self.ledger = ledger
        self.provider = provider
        self.prices = prices or PRICES

    async def run(self, *, agent: str, values: dict[str, Any], output_type: type[T] = str, tools: Sequence[Any] = (), request_limit: int = 8, attachments: Sequence[PdfPage] = (), first_tool: str | None = None, tier: str | None = None) -> T:  # type: ignore[assignment]
        output, _history = await self.run_with_history(
            agent=agent, values=values, output_type=output_type, tools=tools,
            request_limit=request_limit, attachments=attachments, first_tool=first_tool, tier=tier,
        )
        return output

    async def run_with_history(self, *, agent: str, values: dict[str, Any] | None = None, input_items: list[Any] | None = None, output_type: type[T] = str, tools: Sequence[Any] = (), request_limit: int = 8, attachments: Sequence[PdfPage] = (), first_tool: str | None = None, tier: str | None = None) -> tuple[T, list[Any]]:  # type: ignore[assignment]
        spec = SPECS[agent]
        tier = tier or spec.tier  # a routine step can run a usually-Standard agent on the cheaper tier
        state = self.ledger.state()
        remaining = _limit(self.ledger, state) - state.spent_usd - _unrecorded(self.ledger)
        if remaining <= 0:
            raise SpendLimitReached(f"This project reached its ${state.limit_usd:.2f} AI spending limit." if _limit(self.ledger, state) >= state.limit_usd else "This round reached its spending cap.")
        model, name, options = self.provider.resolve(tier)
        if name not in self.prices:
            raise RuntimeError(f"No price is set for {name}. Add one before using this model.")
        price = self.prices[name]

        settings: dict[str, Any] = {}
        if price.output > 0:
            settings["max_tokens"] = max(16, min(64000, int(remaining / price.output * 1e6)))
        if options.get("effort"):
            # Ask for a summary of the reasoning, so tool calls in the logs have an explanation.
            from openai.types.shared import Reasoning

            settings["reasoning"] = Reasoning(effort=options["effort"], summary="auto")
        if first_tool:
            settings["tool_choice"] = first_tool  # The SDK returns to free choice after this call.

        live = jobs.agent_began(self.ledger, agent, spec.area, spec.title)
        budget = _budget_hooks()(price, self.ledger, spec, live, request_limit=request_limit)
        sdk_agent = _sdk().Agent(name=spec.title, instructions=system_prompt(spec), model=model, tools=[_sdk_tool(t, budget=budget) for t in tools], output_type=_output_schema(output_type), model_settings=_sdk().ModelSettings(**settings))

        if input_items is not None:
            message: Any = input_items
        else:
            text = render_input(spec, values or {})
            message = text
            if attachments:
                message = [{"role": "user", "content": [{"type": "input_text", "text": text}, *[{"type": "input_image", "image_url": a.data_url, "detail": "high"} if isinstance(a, Photo) else {"type": "input_file", "file_data": a.data_url(), "filename": a.filename} for a in attachments]]}]

        extra = {"model_provider": options["provider"]} if options.get("provider") else {}
        config = _sdk().RunConfig(
            **extra,
            workflow_name=f"{state.meta.get('name', 'Project')}: {spec.title}",
            group_id=str(self.ledger.root.name),
            trace_metadata={"agent": agent, "area": spec.area, "tier": tier},
            trace_include_sensitive_data=True,
            tracing_disabled=not options.get("trace"),
        )
        running = _IN_FLIGHT.setdefault(str(self.ledger.root), [])
        running.append(budget)
        try:
            result = await _sdk().Runner.run(sdk_agent, message, max_turns=request_limit, hooks=budget, run_config=config)
            history = result.to_input_list() if hasattr(result, "to_input_list") else []
            return result.final_output, history
        except _sdk().MaxTurnsExceeded as exc:
            raise TurnLimitReached("This run stopped after too many steps.", trace=budget.trace) from exc
        except Exception as exc:  # the SDK wraps a stop raised in a tool ("Error running tool ..."): callers must see the stop itself
            stop = _stop_in(exc)
            if stop is not None and stop is not exc:
                raise stop from None
            raise
        finally:
            running.remove(budget)
            jobs.agent_ended(self.ledger, live)
            if budget.usage is not None and budget.usage.requests:
                self.ledger.append(
                    Actor.system("gateway"), "spend.recorded", agent=agent, area=spec.area, tier=tier, model=name,
                    usd=round(budget.cost(), 6), requests=budget.usage.requests, input=budget.usage.input_tokens, cached=getattr(getattr(budget.usage, "input_tokens_details", None), "cached_tokens", 0) or 0, output=budget.usage.output_tokens,
                )


def _for_person(text: str) -> str:
    """Tool descriptions speak to the agent ("your scripts"); the live line speaks about it ("its scripts")."""
    import re

    swaps = {"your": "its", "Your": "Its", "you": "it", "You": "It", "yourself": "itself"}
    return re.sub(r"\b(yourself|[Yy]our|[Yy]ou)\b", lambda m: swaps[m.group(1)], text)
