"""Does the design do what we said? Each requirement points to a test, and each test to a measured result.

Results are recorded by a person, or come from the free automatic checks. Pass or fail against a number is worked out by code.
A result stops counting as soon as something it depended on changes.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from typing import Any, Literal

from .schema import BaseModel, Field

from . import memo, depgraph, evidence, proof
from .gateway import Gateway
from .ledger import Actor, Ledger, LedgerError, ProjectState

OWNERS = ("Mechanical", "Electrical", "Software", "Procurement", "Simulation")
ACTOR = Actor.agent("controller")
EARLY = re.compile(r"\bbefore\s+(?:\w+\s+){0,2}(?:purchas|buy|order|construct)", re.I)


class TraceError(LedgerError):
    pass


class PlannedTest(BaseModel):
    covers: list[str] = Field(description="Keys of the requirements this test proves")
    title: str
    owner: Literal["Mechanical", "Electrical", "Software", "Procurement", "Simulation"]
    procedure: str = Field(description="The steps a person follows, in order")
    pass_if: str = Field(description="The exact condition for passing, in plain words")
    metric: str | None = Field(description="What is measured, if it's a number. Null for a yes-or-no test")
    unit: str | None
    min: float | None = Field(description="Lowest passing value. Null if there's no lower limit")
    max: float | None = Field(description="Highest passing value. Null if there's no upper limit")
    uses: list[str] = Field(description="Part numbers from the project that this result depends on. Use only names listed")
    stage: Literal["design", "before_buying", "built"] = Field(default="built", description="design: can be done on paper or on screen now. before_buying: must be done before money is spent. built: needs the real hardware")
    automatic: Literal["none", "message_check", "firmware_build", "app_check"] = Field(default="none", description="The free automatic check that truly proves this, or none")
    proof: Literal["design", "simulation", "software", "bench", "device"] | None = Field(default=None, description="What a pass really shows. design: worked out on paper. simulation: a model behaves. software: the real code runs, away from the device. bench: real parts, tested separately. device: the finished thing itself")


class TestPlan(BaseModel):
    tests: list[PlannedTest]
    cannot_test: list[str] = Field(description="Keys of requirements too vague to test, each followed by what's missing")


def _active(state: ProjectState, status: str | None = None) -> list[dict[str, Any]]:
    """Tests still in play: a rejected or retired (superseded) test no longer covers its requirement, so a new one is planned."""
    return [t for t in state.of_type("test", status) if t["status"] not in ("rejected", "superseded")]


def outdated_tests(ledger: Ledger, state: ProjectState | None = None) -> dict[str, str]:
    """Tests written before a requirement they cover was reworded, unless a person said the test still proves the new wording.
    Returns {test id: why}. Code decides from event times; it doesn't judge whether the old test still fits."""
    state = state or ledger.state()
    written: dict[str, str] = {}
    confirmed: dict[str, str] = {}
    kept: set[tuple[str, str]] = set()
    for e in ledger.events():
        d = e["data"]
        if e["kind"] == "record.proposed":
            written.setdefault(d.get("id", ""), e["at"])
        elif e["kind"] == "record.confirmed":
            confirmed.setdefault(d.get("id", ""), e["at"])
        elif e["kind"] == "test.kept":
            kept.add((d.get("test", ""), d.get("requirement", "")))
    current = {_key(r): r for r in requirements(state)}
    out: dict[str, str] = {}
    for test in _active(state):
        since = written.get(test["id"], "")
        for key in test["fields"].get("covers", []):
            req = current.get(key)
            if req and req["fields"].get("replaces") and confirmed.get(req["id"], "") > since and (test["id"], req["id"]) not in kept:
                out[test["id"]] = f"{key} was reworded after this test was written. Rewrite the test, or keep it if it still proves the new wording."
    return out


def rewrite_test(ledger: Ledger, test_id: str, actor: Actor) -> None:
    """Retires a test so its requirement is uncovered again and a new test is planned for the current wording."""
    test = ledger.state().records.get(test_id)
    if not test or test["type"] != "test" or test["status"] in ("rejected", "superseded"):
        raise TraceError("That test isn't active.")
    ledger.append(actor, "record.superseded", id=test_id, reason="Rewritten: its requirement was reworded, so a new test is planned for the current wording.")


def keep_test(ledger: Ledger, test_id: str, actor: Actor) -> None:
    """A person says an outdated test still proves its reworded requirements."""
    state = ledger.state()
    test = state.records.get(test_id)
    if not test or test_id not in outdated_tests(ledger, state):
        raise TraceError("That test isn't outdated.")
    current = {_key(r): r for r in requirements(state)}
    for key in test["fields"].get("covers", []):
        if key in current:
            ledger.append(actor, "test.kept", test=test_id, requirement=current[key]["id"])


def _key(requirement: dict[str, Any]) -> str:
    return requirement["fields"].get("key", requirement["id"])


def requirements(state: ProjectState) -> list[dict[str, Any]]:
    return state.of_type("requirement", "confirmed")


def _known_names(state: ProjectState) -> set[str]:
    return {p["fields"]["number"] for p in state.of_type("part") if p["status"] != "rejected"} | {c["fields"]["part_number"] for c in state.of_type("component") if c["status"] != "rejected"} | set(state.packets)


def _described_names(state: ProjectState) -> list[dict[str, str]]:
    parts = [{"name": p["fields"]["number"], "what": p["fields"].get("name", "")} for p in state.of_type("part") if p["status"] != "rejected"]
    components = [{"name": c["fields"]["part_number"], "what": c["fields"].get("role", "")} for c in state.of_type("component") if c["status"] != "rejected"]
    return parts + components + [{"name": n, "what": "Data packet"} for n in state.packets]


def uncovered(state: ProjectState) -> list[dict[str, Any]]:
    covered = {key for t in _active(state) for key in t["fields"]["covers"]}
    return [r for r in requirements(state) if _key(r) not in covered]


def clarifications(events: list[dict[str, Any]]) -> dict[str, str]:
    return {e["data"]["key"]: e["data"]["answer"] for e in events if e["kind"] == "requirement.clarified"}


def clarify(ledger: Ledger, key: str, answer: str, actor: Actor) -> None:
    """A vague requirement needs one fact from a person, such as the most they'd pay. Then a test can be written."""
    if len(answer.strip()) < 3:
        raise TraceError("Say what you'd accept.")
    if key not in {_key(r) for r in uncovered(ledger.state())}:
        raise TraceError("That requirement doesn't need this.")
    ledger.append(actor, "requirement.clarified", key=key, answer=answer.strip())


def plan_problems(tests: list[PlannedTest], covering: dict[str, str]) -> list[str]:
    """What's wrong with planned tests, whoever wrote them. covering maps each requirement key they may cover to its text."""
    problems = [f"{t.title}: unknown requirement {k}." for t in tests for k in t.covers if k not in covering]
    problems += [f"{t.title}: the lowest value is above the highest." for t in tests if t.min is not None and t.max is not None and t.min > t.max]
    problems += [f"{t.title}: a measured test needs a limit, or set metric to null." for t in tests if t.metric and t.min is None and t.max is None]
    early = {k for k, text in covering.items() if EARLY.search(text)}
    problems += [f"{t.title}: its requirement says before buying or building, so stage can't be built." for t in tests if t.stage == "built" and early.intersection(t.covers)]
    problems += [p for t in tests if (p := proof.problem(t.title, t.proof, t.stage, t.owner))]
    return problems


async def plan_tests(ledger: Ledger, gateway: Gateway) -> dict[str, Any]:
    state = ledger.state()
    needed = uncovered(state)
    if not needed:
        return {"created": 0}
    names = _known_names(state)
    keys = {_key(r) for r in needed}
    answers = clarifications(ledger.events())
    # Why the person turned down earlier tests of these requirements, so the new plan doesn't repeat them
    said = {e["data"]["id"]: e["data"]["reason"] for e in ledger.events() if e["kind"] == "record.rejected" and e["data"].get("reason")}
    turned_down = [f"The person rejected the test '{t['fields'].get('title')}' ({', '.join(t['fields'].get('covers', []))}): {said[t['id']]}"
                   for t in state.of_type("test", "rejected") if t["id"] in said and keys.intersection(t["fields"].get("covers", []))]
    feedback = "\n".join(turned_down)
    for _attempt in range(2):
        plan: TestPlan = await gateway.run(agent="test_planner", output_type=TestPlan, values={"project": state.meta, "requirements": [{"key": _key(r), "text": r["fields"]["text"], "planned_check": r["fields"].get("verification"), "the_person_would_accept": answers.get(_key(r))} for r in needed], "parts_and_components": _described_names(state), "feedback": feedback})
        problems = plan_problems(plan.tests, {_key(r): r["fields"]["text"] for r in needed})
        done = {k for t in plan.tests for k in t.covers} | {entry.split()[0].rstrip(":,") for entry in plan.cannot_test if entry.split()}
        problems += [f"Requirement {k} has no test. Add one, or list it under cannot_test." for k in sorted(keys - done)]
        if not problems:
            break
        feedback = "\n".join(turned_down + problems)
    else:
        raise TraceError("The test plan had problems that couldn't be fixed: " + " ".join(problems))
    number = len(state.of_type("test"))
    for test in plan.tests:
        number += 1
        ledger.propose(ACTOR, "test", key=f"T{number}", covers=[k for k in test.covers if k in keys], title=test.title, owner=test.owner, procedure=test.procedure, pass_if=test.pass_if, metric=test.metric, unit=test.unit, min=test.min, max=test.max, uses=[u for u in test.uses if u in names], stage=test.stage, automatic=test.automatic, **({"proof": test.proof} if test.proof else {}))
    if plan.cannot_test:
        ledger.append(Actor.system("headquarters"), "test.untestable", items=plan.cannot_test)
    return {"created": len(plan.tests)}


def _results(ledger: Ledger) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    results: dict[str, dict[str, Any]] = {}
    edited: dict[str, list[str]] = {}
    for event in ledger.events():
        d = event["data"]
        if event["kind"] == "test.result":
            results[d["test"]] = {**d, "by": event["actor"]["name"], "at": event["at"]}
        elif event["kind"] == "test.dependencies":
            edited[d["test"]] = d["uses"]
    return results, edited


def _judge(f: dict[str, Any], value: float | None, outcome: str) -> str:
    """A measured value is judged against the limits; a yes-or-no test keeps the outcome it was given."""
    if not f.get("metric"):
        return outcome
    return "passed" if (f.get("min") is None or value >= f["min"]) and (f.get("max") is None or value <= f["max"]) else "failed"


def _wording(ledger: Ledger, test: dict[str, Any]) -> str:
    """Changes when the test, or a requirement it covers, is reworded."""
    f = test["fields"]
    said = {_key(r): r["fields"]["text"] for r in requirements(ledger.state())}
    parts = [f.get(k) for k in ("title", "procedure", "pass_if", "metric", "unit", "min", "max", "stage", "proof")] + [said.get(k) for k in f.get("covers", [])]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()[:16]


def to_review(ledger: Ledger, test_keys: list[str]) -> dict[str, Any]:
    """The tests exactly as they stand, for a reviewer. Each carries a code that changes with its wording, and a review is
    only accepted with the current one, so it can't be recorded against text the reviewer never saw."""
    said = {_key(r): r["fields"]["text"] for r in requirements(ledger.state())}
    tests = [approved_test(ledger, k) for k in test_keys] if test_keys else ledger.state().of_type("test", "confirmed")
    shown = ("title", "procedure", "pass_if", "metric", "unit", "min", "max", "stage", "proof")
    return {"tests": [{"test_key": t["fields"]["key"], "requirements": {k: said.get(k, "") for k in t["fields"].get("covers", [])},
                       **{k: t["fields"][k] for k in shown if t["fields"].get(k) not in (None, "")}, "code": _wording(ledger, t)[:8]} for t in tests],
            "forReviewer": "For each test, say no_issue or issues with a concrete failure, and repeat its code."}


def review(ledger: Ledger, test_key: str, by: str, model: str, same_vendor: Any, verdict: str, notes: str, actor: Actor, code: str = "") -> None:
    """Someone other than the author says whether a test would really show what its requirement claims. It's advice, shown
    beside the test: it never passes or blocks one. Code can't check who the reviewer really was, so it records what was said."""
    test = approved_test(ledger, test_key)
    if code.strip() != _wording(ledger, test)[:8]:
        raise TraceError(f"The code doesn't match {test_key} as it stands now. Give the reviewer the text from tests to_review, and pass back the code they read there.")
    if verdict not in ("no_issue", "issues"):
        raise TraceError("verdict must be no_issue or issues.")
    if verdict == "issues" and len(notes.strip()) < 8:
        raise TraceError("Say what's wrong with the test.")
    if not by.strip() or not model.strip() or not isinstance(same_vendor, bool):
        raise TraceError("Say who reviewed it: by, model, and same_vendor (true if the author's model comes from the same company).")
    wrote = {e["actor"]["name"].lower() for e in ledger.events() if e["kind"] == "record.proposed" and e["data"].get("id") == test["id"]}
    if by.strip().lower() in wrote | {actor.name.lower()}:
        raise TraceError("The author can't review their own test.")
    ledger.append(actor, "test.reviewed", test=test["id"], by=by.strip()[:80], model=model.strip()[:80], same_vendor=same_vendor, verdict=verdict, notes=notes.strip()[:1500], wording=_wording(ledger, test))


def reviews(ledger: Ledger) -> dict[str, dict[str, Any]]:
    """The latest review of each test, by test ID."""
    return {e["data"]["test"]: {**e["data"], "at": e["at"]} for e in ledger.events() if e["kind"] == "test.reviewed"}


def blocked_tests(ledger: Ledger) -> dict[str, dict[str, Any]]:
    """Tests whose last attempt couldn't run, with why: {test id: {reason, at}}. A result recorded later clears it."""
    out: dict[str, dict[str, Any]] = {}
    for event in ledger.events():
        if event["kind"] == "test.blocked":
            out[event["data"]["test"]] = {"reason": event["data"]["reason"], "at": event["at"]}
        elif event["kind"] == "test.result":
            out.pop(event["data"]["test"], None)
    return out


def approved_test(ledger: Ledger, test_key: str) -> dict[str, Any]:
    approved = ledger.state().of_type("test", "confirmed")
    test = next((t for t in approved if t["fields"].get("key", "").lower() == test_key.strip().lower()), None)
    if test is None:
        raise TraceError(f"There's no approved test {test_key}. Approved tests: {', '.join(t['fields'].get('key', '') for t in approved) or 'none yet'}.")
    return test


def block(ledger: Ledger, test_key: str, reason: str, actor: Actor) -> None:
    """A test couldn't be carried out. That's neither a pass nor a failure, and it never replaces a result that still counts."""
    if len(reason.strip()) < 8:
        raise TraceError("Say what stopped the test, and what would let it run.")
    ledger.append(actor, "test.blocked", test=approved_test(ledger, test_key)["id"], reason=reason.strip()[:600])


def evidence_problem(ledger: Ledger, test: dict[str, Any], cited: list[str]) -> str | None:
    """Why the cited checks no longer speak for this test: something it relies on changed after they ran."""
    by_id = {e["id"]: e for e in ledger.events()}
    f = test["fields"]
    uses = _results(ledger)[1].get(test["id"], f.get("uses", []))
    nodes = depgraph.build(ledger).closure(uses, f.get("covers", []), f["owner"])
    for c in cited:
        if c in by_id and (why := evidence.why_old(ledger, by_id[c], nodes)):
            return why
    return None


def _test_view(ledger: Ledger, test: dict[str, Any], results: dict[str, dict[str, Any]], edited: dict[str, list[str]], graph: depgraph.Graph, proposed: dict[str, list[dict[str, Any]]] | None = None, outdated: dict[str, str] | None = None, blocked: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    from . import ci, facts

    f = {**test["fields"], "uses": edited.get(test["id"], test["fields"].get("uses", []))}
    result = results.get(test["id"])
    nodes = graph.closure(f["uses"], f["covers"], f["owner"])
    stale: list[str] = []
    if result:
        before = result.get("snapshot", {})
        now = graph.snapshot(nodes)
        stale = sorted({graph.labels.get(n, n.split(":", 1)[-1]) for n in {*before, *now} if before.get(n) != now.get(n)} | set(evidence.changed_files(ledger.root, result.get("file_versions") or {})) | set(facts.changed(ledger, result.get("facts") or {})))
    automatic = f.get("automatic", "none")
    state = "needs_approval" if test["status"] == "proposed" else ci.automatic_state(ledger, automatic) if automatic != "none" else "not_tested" if not result else "retest" if stale else result["outcome"]
    why_outdated = (outdated if outdated is not None else outdated_tests(ledger)).get(test["id"], "")
    if why_outdated and state != "needs_approval":
        state = "outdated"
    stopped = (blocked_tests(ledger) if blocked is None else blocked).get(test["id"])
    if stopped and state in ("not_tested", "retest"):
        state = "blocked"
    return {"id": test["id"], **f, "outdatedBecause": why_outdated, "proposals": (proposals(ledger) if proposed is None else proposed).get(test["id"], []), "stage": f.get("stage", "built"), "automatic": automatic, "proof": proof.of_test(f), "blockedBecause": stopped["reason"] if stopped and state == "blocked" else "", "status": test["status"], "state": state, "result": {k: v for k, v in result.items() if k not in ("snapshot", "file_versions", "facts")} if result else None, "staleBecause": stale, "relies": sorted(graph.labels[n] for n in nodes if not n.startswith("requirement:"))}


def deviations(ledger: Ledger) -> list[dict[str, Any]]:
    """A deviation only applies to the wording it was accepted against."""
    state = ledger.state()
    current = {_key(r): r["fields"]["text"] for r in requirements(state)}
    out: dict[str, dict[str, Any]] = {}
    for event in ledger.events():
        d = event["data"]
        if event["kind"] == "deviation.accepted":
            out[d["id"]] = {**d, "status": "active"}
        elif event["kind"] == "deviation.closed" and d["id"] in out:
            out[d["id"]].update(status="closed", closedBecause=d["reason"])
    for item in out.values():
        if item["status"] == "active" and current.get(item["key"]) != item["text"]:
            item["status"] = "outdated"
    return list(out.values())


def close_deviation(ledger: Ledger, deviation_id: str, reason: str, actor: Actor) -> None:
    if len(reason.strip()) < 8:
        raise TraceError("Say what changed, so the record explains why this closed.")
    if not any(d["id"] == deviation_id and d["status"] == "active" for d in deviations(ledger)):
        raise TraceError("That deviation isn't active.")
    ledger.append(actor, "deviation.closed", id=deviation_id, reason=reason.strip())


def view(ledger: Ledger) -> dict[str, Any]:
    return memo.remembered(ledger, "traceability.view", lambda: _view(ledger))


def _view(ledger: Ledger) -> dict[str, Any]:
    state = ledger.state()
    results, edited = _results(ledger)
    graph = depgraph.build(ledger)
    live_keys = {_key(r) for r in requirements(state)}
    proposed = proposals(ledger)  # read once for every test, not once per test
    outdated = outdated_tests(ledger, state)
    blocked = blocked_tests(ledger)
    reviewed = reviews(ledger)
    records = {t["id"]: t for t in _active(state)}
    wanted = proof.needed(ledger)
    tests = [_test_view(ledger, t, results, edited, graph, proposed, outdated, blocked) for t in _active(state)]
    for test in tests:
        seen = reviewed.get(test["id"])
        test["review"] = {**{k: seen[k] for k in ("by", "model", "same_vendor", "verdict", "notes", "at")}, "current": seen["wording"] == _wording(ledger, records[test["id"]])} if seen else None
        test["covers"] = [k for k in test["covers"] if k in live_keys] or test["covers"]
    accepted = {d["key"]: d for d in deviations(ledger) if d["status"] == "active"}
    rows = []
    for req in requirements(state):
        key = _key(req)
        mine = [t for t in tests if key in t["covers"]]
        states = {t["state"] for t in mine}
        status = "no_test" if not mine else "failed" if "failed" in states else "blocked" if "blocked" in states else "retest" if states & {"retest", "outdated"} else "needs_approval" if "needs_approval" in states else "not_tested" if "not_tested" in states else "proven"
        shown = [t["proof"] for t in mine if t["state"] == "passed"]
        if status == "proven" and proof.short_of(wanted.get(key, ""), shown):
            status = "partial"  # everything planned passed, but none of it is the kind of proof this needs
        if key in accepted and status != "proven":
            status = "deviated"
        rows.append({"id": req["id"], "key": key, "text": req["fields"]["text"], "personSaid": req["fields"].get("person_said", ""), "addedBecause": req["fields"].get("added_because", ""), "status": status, "proofNeeded": wanted.get(key, ""), "provenBy": proof.best(shown), "tests": [t["key"] for t in mine], "deviation": accepted[key]["what"] if status == "deviated" else None})
    untestable_event = next((e for e in reversed(ledger.events()) if e["kind"] == "test.untestable"), None)
    untestable = list(untestable_event["data"]["items"]) if untestable_event else []
    if untestable_event:  # a requirement reworded since then gets a fresh look, so its old "can't be tested" note no longer applies
        confirmed_at = {e["data"].get("id"): e["at"] for e in ledger.events() if e["kind"] == "record.confirmed"}
        reworded = {_key(r) for r in requirements(state) if r["fields"].get("replaces") and confirmed_at.get(r["id"], "") > untestable_event["at"]}
        untestable = [u for u in untestable if not u.split() or u.split()[0].rstrip(":,") not in reworded]
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("proven", "partial", "deviated", "failed", "blocked", "retest", "not_tested", "needs_approval", "no_test")}
    return {"rows": rows, "tests": tests, "counts": counts, "total": len(rows), "untestable": untestable, "dependencyOptions": depgraph.options(graph), "deviations": deviations(ledger), "dropped": [e["data"] for e in ledger.events() if e["kind"] == "requirement.dropped"]}


def after_build(ledger: Ledger) -> list[dict[str, Any]]:
    """What each department will measure once the hardware is built, with its provisional value and method: each
    department's latest list."""
    latest: dict[str, dict[str, Any]] = {}
    for e in ledger.events():
        if e["kind"] == "measure.after_build":
            latest[e["data"]["department"]] = {"department": e["data"]["department"], "items": e["data"]["items"], "at": e["at"][:10]}
    return [v for v in latest.values() if v["items"]]


def tests_due(ledger: Ledger, stage: str) -> list[dict[str, Any]]:
    """Approved tests from this stage that haven't passed. An accepted deviation means its test isn't owed."""
    data = view(ledger)
    excused = {r["key"] for r in data["rows"] if r["status"] == "deviated"}
    return [t for t in data["tests"] if t["status"] == "confirmed" and t["stage"] == stage and t["state"] != "passed" and not set(t["covers"]) <= excused]


def approve_all(ledger: Ledger, actor: Actor) -> int:
    waiting = ledger.state().of_type("test", "proposed")
    for test in waiting:
        ledger.append(actor, "record.confirmed", id=test["id"])
    return len(waiting)


def record_result(ledger: Ledger, test_id: str, value: float | None, outcome: str, evidence: str, actor: Actor, auto_why: str = "", file_versions: dict[str, str] | None = None, fact_stamps: dict[str, str] | None = None) -> str:
    """A number is judged against the limits by code, so nobody marks their own work."""
    test = ledger.state().records.get(test_id)
    if not test or test["type"] != "test" or test["status"] != "confirmed":
        raise TraceError("Approve this test before recording a result.")
    if test["fields"].get("automatic", "none") != "none":
        raise TraceError("This test is decided by the automatic check.")
    if len(evidence.strip()) < 8:
        raise TraceError("Say how you measured it, so someone else could repeat it.")
    f = test["fields"]
    if f.get("metric"):
        if value is None:
            raise TraceError(f"Enter the measured {f['metric']}.")
        outcome = _judge(f, value, outcome)
    elif outcome not in ("passed", "failed"):
        raise TraceError("Say whether it passed.")
    graph = depgraph.build(ledger)
    uses = _results(ledger)[1].get(test_id, f.get("uses", []))
    ledger.append(actor, "test.result", test=test_id, value=value, outcome=outcome, evidence=evidence.strip(), snapshot=graph.snapshot(graph.closure(uses, f["covers"], f["owner"])),
                  **({"file_versions": file_versions} if file_versions else {}), **({"facts": fact_stamps} if fact_stamps else {}), **({"auto": True, "why": auto_why} if auto_why else {}))
    return outcome


def propose_result(ledger: Ledger, test_key: str, value: float | None, outcome: str, evidence: str, files: list[str], actor: Actor, evidence_events: list[str] | None = None,
                   facts_used: Any = None, harmless: str = "") -> str:
    """An agent proposes a test's result from its work, such as a simulation run, with the result files. Only a person
    records results, so it waits for them to accept it; the number is still judged against the limits by code."""
    import uuid

    from . import control, facts

    outcome = {"pass": "passed", "fail": "failed"}.get(outcome, outcome)
    test = approved_test(ledger, test_key)
    if test["fields"].get("metric") and value is None:
        raise TraceError(f"{test_key} is judged by its {test['fields']['metric']}: give the measured value.")
    if not test["fields"].get("metric") and outcome not in ("passed", "failed"):
        raise TraceError("outcome must be passed or failed.")
    if len(evidence.strip()) < 8:
        raise TraceError("Say how it was measured, so someone else could repeat it.")
    passing = _judge(test["fields"], value, outcome) == "passed"
    stamps: dict[str, str] = {}
    if passing and facts_used is None and test["fields"].get("proof") == "design":
        raise TraceError(f"{test_key} is worked out on paper: list in facts the outside facts it rests on, such as [\"F1\"], or [] if there are none.")
    if passing and facts_used:
        try:
            stamps = facts.rely_on(ledger, facts_used)
        except facts.FactError as exc:
            raise TraceError(str(exc)) from exc
    if passing and test["fields"].get("proof") == "software":
        cited = {str(x) for x in evidence_events or []}
        events = ledger.events()
        checks = [e for e in events if e["id"] in cited]
        caught = {(t["file"], t["old"], t["new"]) for e in checks for t in control.tries(e) if t["caught"]}
        if len(caught) < control.ENOUGH:
            raise TraceError(f"{test_key} can't pass yet: its checks have been shown to fail on broken code {len(caught)} of {control.ENOUGH} times. Run cobuilder verify with mistakes, {control.ENOUGH} or more different realistic errors, and cite that check.")
        missed = control.slipped(ledger.root, events, {f for e in checks for f in e["data"].get("file_versions") or {}})
        if missed and len(harmless.strip()) < 8:
            raise TraceError(f"{test_key} can't pass yet: these planted mistakes got through: " + "; ".join(f"{t['file']}: {t['old'][:80]!r} to {t['new'][:80]!r}" for t in missed[:5]) + ". Strengthen the check so it catches them, or say in harmless why they change nothing that matters.")
        if missed:
            evidence = f"{evidence.strip()} {len(missed)} planted mistakes got through. The author says they do no harm: {harmless.strip()[:400]}"
    root = ledger.root.resolve()
    kept = []
    for f in files:
        rel = f.strip().replace("\\", "/")
        target = (root / rel).resolve()
        if rel and target.is_file() and root in target.parents:
            kept.append(rel)
    proposal = f"prop_{uuid.uuid4().hex[:10]}"
    ledger.append(actor, "test.result_proposed", id=proposal, test=test["id"], value=value, outcome=outcome, evidence=evidence.strip()[:1500], files=kept[:20],
                  evidence_events=[str(x) for x in (evidence_events or [])][:12], **({"facts": stamps} if stamps else {}))
    return proposal


def proposals(ledger: Ledger) -> dict[str, list[dict[str, Any]]]:
    """Results agents proposed that nobody has accepted or dismissed yet, by test ID."""
    out: dict[str, list[dict[str, Any]]] = {}
    events = ledger.events()
    closed = {e["data"]["id"] for e in events if e["kind"] in ("test.result_accepted", "test.result_dismissed")}
    for e in events:
        if e["kind"] == "test.result_proposed" and e["data"]["id"] not in closed:
            out.setdefault(e["data"]["test"], []).append({**e["data"], "by": e["actor"]["name"], "at": e["at"]})
    return out


def accept_proposal(ledger: Ledger, proposal_id: str, actor: Actor, auto_why: str = "") -> str:
    """The person accepts a proposed result: it's recorded as theirs, with the agent's evidence and files."""
    found = next((p for ps in proposals(ledger).values() for p in ps if p["id"] == proposal_id), None)
    if found is None:
        raise TraceError("That proposed result isn't waiting.")
    test = ledger.state().records.get(found["test"])
    cited = [e for e in ledger.events() if e["id"] in (found.get("evidence_events") or [])]
    stamped = [e["id"] for e in cited if e["data"].get("versions") is not None]
    if test and (why := evidence_problem(ledger, test, stamped)):
        raise TraceError(f"This result is out of date: {why}. Run the check again and propose the new result.")
    from . import facts

    if moved := facts.changed(ledger, found.get("facts") or {}):
        raise TraceError(f"This result is out of date: {', '.join(moved)} changed. Check it again and propose the new result.")
    file_versions = {rel: v for e in cited for rel, v in (e["data"].get("file_versions") or {}).items()}
    said = found["evidence"] + (f" Files: {', '.join(found['files'])}." if found["files"] else "") + "".join(f" Limits: {x}" for x in dict.fromkeys(e["data"]["limits"] for e in cited if e["data"].get("limits"))) + f" Proposed by {found['by']}."
    outcome = record_result(ledger, found["test"], found["value"], found["outcome"], said, actor, auto_why=auto_why, file_versions=file_versions, fact_stamps=found.get("facts"))
    ledger.append(actor, "test.result_accepted", id=proposal_id, **({"auto": True} if auto_why else {}))
    return outcome


def dismiss_proposal(ledger: Ledger, proposal_id: str, reason: str, actor: Actor) -> None:
    ledger.append(actor, "test.result_dismissed", id=proposal_id, reason=reason.strip()[:600])


def set_dependencies(ledger: Ledger, test_id: str, uses: list[str], actor: Actor) -> None:
    test = ledger.state().records.get(test_id)
    if not test or test["type"] != "test":
        raise TraceError("Test not found.")
    graph = depgraph.build(ledger)
    unknown = [u for u in uses if graph.resolve(u) is None]
    if unknown:
        raise TraceError(f"Not in this project: {', '.join(unknown)}.")
    ledger.append(actor, "test.dependencies", test=test_id, uses=list(dict.fromkeys(uses)))


def csv_export(ledger: Ledger) -> str:
    """A copy for reports. The project's own record stays the source of truth."""
    data = view(ledger)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Requirement", "Text", "Requirement status", "Test", "Test title", "Owner", "Passes if", "Depends on", "Test status", "Measured", "Unit", "How measured", "Recorded by"])
    tests = {t["key"]: t for t in data["tests"]}
    for row in data["rows"]:
        for key in row["tests"] or [""]:
            t = tests.get(key)
            result = (t or {}).get("result") or {}
            writer.writerow([row["key"], row["text"], row["status"], key, t["title"] if t else "", t["owner"] if t else "", t["pass_if"] if t else "", "; ".join(t["relies"]) if t else "", t["state"] if t else "", result.get("value", ""), t.get("unit") or "" if t else "", result.get("evidence", ""), result.get("by", "")])
    return out.getvalue()


def affected_tests(ledger: Ledger, name: str) -> list[dict[str, Any]]:
    """Tests already passed that a change to this named thing would undo."""
    if not name:
        return []
    graph = depgraph.build(ledger)
    node = graph.resolve(name) or f"requirement:{name}"
    touched = graph.expand(node) if ":" in node and node in graph.fingerprints else {node}
    return [t for t in view(ledger)["tests"] if t["state"] == "passed" and touched & graph.closure(t["uses"], t["covers"], t["owner"])]
