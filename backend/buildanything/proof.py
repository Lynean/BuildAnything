"""What kind of proof a requirement needs, and what kind a test can give.

Code enforces that weaker proof never stands in for stronger: a passing simulation can't prove a claim about the real
device. The person sees the kind on every requirement. Non-goals: code can't tell whether a test's stated kind is honest
beyond what its stage and owner rule out, and older records that never stated a kind are labelled, not failed.
"""
from __future__ import annotations

from typing import Any

from .ledger import Ledger, LedgerError

# kind -> how a person reads it. "software" is the real program or firmware code, run somewhere other than the device.
KINDS = {"design": "on paper", "simulation": "in simulation", "software": "by running the code", "bench": "on the bench", "device": "on the real device"}
# kind needed -> kinds that satisfy it
ENOUGH = {
    "design": ("design", "simulation", "software", "bench", "device"), "simulation": ("simulation", "bench", "device"),
    "software": ("software", "bench", "device"), "bench": ("bench", "device"), "device": ("device",),
}


class ProofError(LedgerError):
    pass


def known(kind: Any) -> str:
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        raise ProofError(f"The kind of proof must be one of: {', '.join(KINDS)}.")
    return kind


def of_test(fields: dict[str, Any]) -> str:
    """The kind a test gives. Tests written before kinds existed get the weakest one their stage allows."""
    if fields.get("proof"):
        return fields["proof"]
    if fields.get("automatic") == "app_check":
        return "software"
    stage = fields.get("stage", "built")
    return {"built": "device", "before_buying": "bench"}.get(stage, "simulation" if fields.get("owner") == "Simulation" else "design")


def problem(title: str, kind: str | None, stage: str, owner: str) -> str | None:
    """Why a test can't give the kind of proof it claims."""
    if kind == "device" and stage != "built":
        return f"{title}: proof from the real device needs stage built."
    if kind == "bench" and stage == "design":
        return f"{title}: bench proof needs real parts, so stage can't be design."
    if owner == "Simulation" and kind in ("software", "bench", "device"):
        return f"{title}: a Simulation test can only give simulation or design proof."
    return None


def needed(ledger: Ledger) -> dict[str, str]:
    """The kind each agreed requirement needs, by key: the last one stated. Rewording a requirement keeps it."""
    records = ledger.state().records
    said: dict[str, str] = {}
    for event in ledger.events():
        d = event["data"]
        if event["kind"] == "requirement.proof_set":
            said[d["key"]] = d["proof_needed"]
        elif event["kind"] == "record.confirmed":
            record = records.get(d.get("id", ""))
            if record and record["type"] == "requirement" and record["fields"].get("proof_needed"):
                said[record["fields"].get("key", record["id"])] = record["fields"]["proof_needed"]
    return said


def require(ledger: Ledger, key: str, kind: Any, actor: Any) -> None:
    """States or raises what a confirmed requirement needs. Asking for less is a change to the requirement itself."""
    kind, key = known(kind), str(key or "").strip()
    if key not in {r["fields"].get("key", r["id"]) for r in ledger.state().of_type("requirement", "confirmed")}:
        raise ProofError(f"There's no agreed requirement {key}.")
    now = needed(ledger).get(key)
    if now and kind != now and kind not in ENOUGH[now]:
        raise ProofError(f"{key} needs proof {KINDS[now]}. Accepting weaker proof is the person's decision: use changes propose with kind requirement and proof_needed.")
    if kind != now:
        ledger.append(actor, "requirement.proof_set", key=key, proof_needed=kind)


def best(kinds: list[str]) -> str:
    return max(kinds, key=list(KINDS).index) if kinds else ""


def short_of(kind_needed: str, kinds: list[str]) -> bool:
    return bool(kind_needed) and not any(k in ENOUGH[kind_needed] for k in kinds)
