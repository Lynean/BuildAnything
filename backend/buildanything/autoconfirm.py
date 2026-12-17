"""Confirms proposed records that a deterministic check already verified, so the person isn't asked to rubber-stamp them.

Code enforces all of it. It applies only when the person chose the 'advisory' or 'rapid' gate profile, left
auto_confirm_verified on, and hasn't paused the project. Only three kinds qualify: a limit whose value was found on the
datasheet page, a component that is neither a safety item nor vague (TBD), and a device fact whose every check passed.
The ledger re-runs eligible() before accepting each confirmation, so no caller can widen it. Each one is recorded with
auto=True and can be undone from the inbox. Non-goals: gates, money, connection writes, nets, requirements and tests
always stay with the person.
"""
from __future__ import annotations

from typing import Any

PROFILES = ("advisory", "rapid")
TYPES = ("parameter", "component", "device_fact")
WHO = "autoconfirm"


def enabled(ledger: Any) -> bool:
    from . import headquarters as hq
    from . import workflow as wf

    events = ledger.events()
    if wf.gate_profile(ledger) not in PROFILES or hq.paused(events):
        return False
    on = wf.DEFAULT_WORKFLOW_POLICY.get("auto_confirm_verified", True)
    for ev in events:
        if ev["kind"] == "workflow.policy_set" and ev["actor"]["kind"] == "human" and ev["data"].get("auto_confirm_verified") is not None:
            on = bool(ev["data"]["auto_confirm_verified"])
    return bool(on)


def _why(ledger: Any, state: Any, record: dict[str, Any], verdicts: dict[str, Any] | None = None) -> str | None:
    """Why this record may confirm itself, or None."""
    if record.get("status") != "proposed" or record.get("type") not in TYPES:
        return None
    f = record["fields"]
    if record["type"] == "parameter":
        return "Its value was found on the datasheet page." if f.get("value_on_page") else None
    if record["type"] == "component":
        from . import designneeds

        return "Not a safety item, and a real part number." if record["id"] in {c["id"] for c in designneeds.bulk_confirmable(state)} else None
    from . import devicefacts

    verdict = (verdicts if verdicts is not None else devicefacts.review(ledger, state)).get(record["id"], {}).get("verdict")
    return "Quoted word for word from a primary document, and no source disagrees." if verdict == "verified" else None


def eligible(ledger: Any, record_id: str) -> bool:
    """The ledger's own re-check before it accepts an automatic confirmation."""
    if not enabled(ledger):
        return False
    state = ledger.state()
    record = state.records.get(record_id)
    return bool(record) and _why(ledger, state, record) is not None


def sweep(ledger: Any) -> list[dict[str, str]]:
    """Confirms every eligible proposed record. Returns [{id, type, why}]."""
    if not enabled(ledger):
        return []
    from . import devicefacts
    from .ledger import Actor, LedgerError

    state = ledger.state()
    verdicts = devicefacts.review(ledger, state) if state.of_type("device_fact", "proposed") else {}
    done: list[dict[str, str]] = []
    for rtype in TYPES:
        for record in state.of_type(rtype, "proposed"):
            why = _why(ledger, state, record, verdicts)
            if not why:
                continue
            try:
                ledger.append(Actor.delegated(WHO), "record.confirmed", id=record["id"], auto=True, why=why)
            except LedgerError:
                continue
            done.append({"id": record["id"], "type": rtype, "why": why})
    return done


def recent(ledger: Any, limit: int = 30) -> list[dict[str, Any]]:
    """Records confirmed automatically that are still confirmed: the person's digest, each undoable."""
    state = ledger.state()
    out = []
    for e in reversed(ledger.events()):
        if e["kind"] == "record.confirmed" and e["data"].get("auto"):
            rec = state.records.get(e["data"]["id"])
            if rec and rec["status"] == "confirmed":
                out.append({"id": rec["id"], "type": rec["type"], "why": e["data"].get("why", ""), "at": e["at"]})
            if len(out) >= limit:
                break
    return out


# ---- Message acknowledgements: the receiving device's own code shows it accepts the message ----

def ack_why(ledger: Any, name: str, consumer: str) -> str | None:
    """A consumer accepts a message once its code actually reads it and the generated files match the definitions."""
    from . import interfaces as itf

    state = ledger.state()
    entry = state.packets.get(name)
    if not entry or consumer not in entry["packet"]["consumers"] or consumer in entry["acks"]:
        return None
    if itf.drift(ledger.root, state) or itf.unwired(ledger.root, state, only=consumer):
        return None
    return f"{consumer}'s code reads {name}, and the generated files match the definition."


def ack_eligible(ledger: Any, name: str, consumer: str) -> bool:
    return enabled(ledger) and ack_why(ledger, name, consumer) is not None


def ack_sweep(ledger: Any) -> list[dict[str, str]]:
    if not enabled(ledger):
        return []
    from .ledger import Actor, LedgerError

    done = []
    for name, entry in ledger.state().packets.items():
        for consumer in entry["packet"]["consumers"]:
            why = ack_why(ledger, name, consumer)
            if not why:
                continue
            try:
                ledger.append(Actor.delegated(WHO), "packet.acked", name=name, consumer=consumer, major=entry["major"], auto=True, why=why)
            except LedgerError:
                continue
            done.append({"packet": name, "consumer": consumer, "why": why})
    return done


# ---- Design-stage test results backed by logged tool output ----

EVIDENCE_KINDS = {"ci.result", "cobuilder.test_result", "conn.write_result", "sim.run_finished", "bench.ran"}
RESULT_STAGES = ("design", "bench", "simulation")  # never a result that needs the real, built device


def _shown(event: dict[str, Any]) -> str:
    """Only what the tool itself printed. Digests, timings and the command also hold numbers, and none of them is a measurement."""
    d = event["data"]
    if event["kind"] == "ci.result":
        return " ".join(str(o.get("tail", "")) for o in d.get("outputs") or [])
    if event["kind"] == "cobuilder.test_result":
        return str(d.get("output", ""))
    if event["kind"] == "conn.write_result":
        return str(d.get("summary", ""))
    return " ".join(str(v) for k, v in d.items() if k not in ("versions", "file_versions", "key"))


def _evidence_ok(event: dict[str, Any], passed: bool) -> bool:
    d = event["data"]
    if event["kind"] == "ci.result":
        return bool(d.get("ran", True)) and bool(d.get("ok")) == passed
    if event["kind"] == "cobuilder.test_result":
        return d.get("status") == ("pass" if passed else "fail")  # a check that couldn't run shows neither
    if event["kind"] == "conn.write_result":
        return bool(d.get("ok"))  # the script ran; what it measured is in its output
    return True


def result_why(ledger: Any, proposal: dict[str, Any]) -> str | None:
    """A proposed result records itself when every cited event is real tool output (never an agent's own words), nothing the
    test relies on changed since it ran, the test is a design-stage test, and the outcome or value is what that output says."""
    from . import proof, traceability

    state = ledger.state()
    test = state.records.get(proposal.get("test", ""))
    cited = [str(x) for x in proposal.get("evidence_events") or []]
    if not test or test["status"] != "confirmed" or test["fields"].get("stage") not in RESULT_STAGES or not cited:
        return None
    by_id = {e["id"]: e for e in ledger.events()}
    events = [by_id.get(c) for c in cited]
    if any(e is None or e["kind"] not in EVIDENCE_KINDS or e["actor"].get("kind") != "system" for e in events):
        return None
    if any(e["kind"] == "cobuilder.test_result" and not e["data"].get("file_versions") for e in events):
        return None  # a check that doesn't say what it covers proves nothing in particular
    if traceability.evidence_problem(ledger, test, cited):
        return None
    f = test["fields"]
    if proof.of_test(f) in ("bench", "device"):
        return None  # only a person can say what real hardware did
    if f.get("metric"):
        value = proposal.get("value")
        if value is None:
            return None
        text = " ".join(_shown(e) for e in events)
        shown = {round(float(x), 6) for x in __import__("re").findall(r"-?\d+(?:\.\d+)?", text)}
        if round(float(value), 6) not in shown or not all(_evidence_ok(e, True) for e in events if e["kind"] != "ci.result"):
            return None
        return f"The measured {f['metric']} ({value:g}) appears in the cited tool output."
    passed = proposal.get("outcome") == "passed"
    if not all(_evidence_ok(e, passed) for e in events):
        return None
    return f"Every cited check {'passed' if passed else 'failed'}, matching the result."


def result_sweep(ledger: Any) -> list[dict[str, str]]:
    if not enabled(ledger):
        return []
    from . import traceability
    from .ledger import Actor

    done = []
    for props in traceability.proposals(ledger).values():
        for prop in props:
            why = result_why(ledger, prop)
            if not why:
                continue
            try:
                outcome = traceability.accept_proposal(ledger, prop["id"], Actor.delegated(WHO), auto_why=why)
            except Exception:  # noqa: BLE001 - it stays waiting for the person
                continue
            done.append({"proposal": prop["id"], "test": prop["test"], "outcome": outcome, "why": why})
    return done


def result_eligible(ledger: Any, kind: str, data: dict[str, Any]) -> bool:
    """The ledger's re-check: a waiting proposal backs this automatic result."""
    if not enabled(ledger):
        return False
    from . import traceability

    waiting = [p for ps in traceability.proposals(ledger).values() for p in ps]
    if kind == "test.result_accepted":
        return any(p["id"] == data.get("id") and result_why(ledger, p) for p in waiting)
    return any(p["test"] == data.get("test") and p.get("value") == data.get("value") and result_why(ledger, p) for p in waiting)
