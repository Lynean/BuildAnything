"""Effort: how long a code writer keeps trying, decided by code from what its attempts cost and whether they get anywhere.
A writer keeps going while each attempt changes what's wrong and the task's spend stays under its cap, and it stops early
when the same problems come back twice, because more of the same won't help. This replaced fixed counts (3 attempts per
call, 2 to 4 calls per reply) that ended rounds just before a good attempt (2026-12-07).
It also picks the model tier (2026-12-07): a writer's first attempt runs on Fast, and only a check refusing it moves the
retry to Standard; a writer whose last few Fast tries were all refused starts on Standard, trying Fast again now and then.
Code never moves anything to Deep. Non-goal: judging the work itself, which the checks and builds do.
"""
from __future__ import annotations

import uuid
from typing import Any

from .ledger import Actor, Ledger

CALL_CAP_USD = 0.80  # one writer call: all its attempts together
CALL_MAX_ATTEMPTS = 6  # a ceiling in case attempts are nearly free
REPLY_CAP_USD = 2.00  # one department reply: all its writer calls together
REPLY_MAX_CALLS = 6
ESCALATE = True  # Fast first, Standard once a check refuses; False keeps every attempt on the agent's own tier
FAST_HISTORY = 3  # skip Fast when this many Fast tries in a row were refused...
FAST_RETRY_EVERY = 10  # ...until this many calls have passed since the last one


class Effort:
    """Spend and progress since it was made, for the given agents. The gateway stamps an agent's own area on its spend (the
    firmware writer is always "Electrical", even for Software's app), so callers count by agent; two departments writing at
    once can share a cap, which only stops a little early."""

    def __init__(self, ledger: Ledger, agent: str | set[str], area: str = "", cap_usd: float = CALL_CAP_USD, max_tries: int = CALL_MAX_ATTEMPTS):
        self.ledger, self.agents, self.area = ledger, {agent} if isinstance(agent, str) else set(agent), area
        self.cap_usd, self.max_tries = cap_usd, max_tries
        self.start = len(ledger.events())
        self.tries = 0
        self.call = uuid.uuid4().hex[:10]
        self.standard_from: int | None = None  # the attempt index where Standard took over

    def spent(self) -> float:
        return sum(float(e["data"].get("usd") or 0) for e in self.ledger.events()[self.start:]
                   if e["kind"] == "spend.recorded" and e["data"].get("agent") in self.agents and (not self.area or e["data"].get("area") == self.area))

    def stop_reason(self, problems: list[list[Any]] | None = None) -> str:
        """Why to stop now, or "" to keep going. problems: what each attempt so far was refused for, oldest first."""
        if self.tries >= self.max_tries:
            return f"{self.tries} attempts, the most for one task"
        spent = self.spent()
        if spent >= self.cap_usd:
            return f"${spent:.2f} spent, the cap for one task"
        if problems and self.standard_from:  # what Fast got wrong doesn't count against Standard's attempts
            problems = problems[self.standard_from:]
        if problems and len(problems) >= 2 and problems[-1] and _same(problems[-1], problems[-2]):
            return "the same problems came back twice, so another attempt won't fix them"
        return ""

    def last_attempt(self) -> bool:
        """True during the final attempt the ceiling allows (tries counts the current one): a writer then saves what it has
        rather than asking for another round."""
        return self.tries >= self.max_tries


    def tier(self, agent: str) -> str | None:
        """The tier for the attempt about to start (call before counting it in tries), or None for the agent's own tier."""
        if not ESCALATE:
            return None
        if self.tries == 0:
            fast = fast_worth_trying(self.ledger, agent)
            self.ledger.append(Actor.system("effort"), "effort.call", agent=agent, call=self.call, fast=fast)
            if fast:
                return "Fast"
            self.standard_from = 0
            return "Standard"
        if self.standard_from is None:
            self.standard_from = self.tries
            self.ledger.append(Actor.system("effort"), "effort.escalated", agent=agent, call=self.call, after=self.tries)
        return "Standard"


def fast_worth_trying(ledger: Ledger, agent: str) -> bool:
    """False when this writer's last FAST_HISTORY Fast tries were all refused and fewer than FAST_RETRY_EVERY calls have
    passed since the latest one: on this project Fast isn't up to it, so the first attempt goes straight to Standard."""
    events = ledger.events()
    calls = [e["data"] for e in events if e["kind"] == "effort.call" and e["data"].get("agent") == agent]
    escalated = {e["data"]["call"] for e in events if e["kind"] == "effort.escalated" and e["data"].get("agent") == agent}
    fast = [i for i, c in enumerate(calls) if c.get("fast")]
    if len(fast) < FAST_HISTORY or not all(calls[i]["call"] in escalated for i in fast[-FAST_HISTORY:]):
        return True
    return len(calls) - 1 - fast[-1] >= FAST_RETRY_EVERY


def _same(a: list[Any], b: list[Any]) -> bool:
    return sorted(str(x) for x in a) == sorted(str(x) for x in b)
