"""One local page showing where a project stands, for a person who wants a look without running Mission Control.

Code builds it from the project's record: what needs the person, which requirements are proven, and what happened lately.
Once opened, it is rewritten after every command that records something, and the page reloads itself. Non-goals: it has no
buttons and changes nothing, it calls no model, and it needs no server.
"""
from __future__ import annotations

import datetime as dt
from html import escape
from pathlib import Path
from typing import Any

from . import changes, cobuilder, gates, headquarters as hq, proof, traceability
from .ledger import Ledger

PAGE = ".cache/state.html"  # .cache is git-ignored in every project
# state -> (what the person reads, colour)
STATES = {
    "proven": ("Proven", "good"), "partial": ("Needs stronger proof", "warn"), "blocked": ("Couldn't be tested", "bad"), "failed": ("Failed", "bad"), "retest": ("Test again", "warn"), "deviated": ("Accepted as is", "info"),
    "not_tested": ("Not tested yet", "quiet"), "needs_approval": ("Test needs your OK", "warn"), "no_test": ("No test yet", "quiet"),
}
ORDER = ("failed", "blocked", "retest", "partial", "needs_approval", "no_test", "not_tested", "deviated", "proven")
CSS = """
:root{--bg:#0c0d0f;--surface:#141518;--border:#30343c;--ink:#e8eaed;--muted:#9aa0ab;--good:#22c55e;--warn:#f59e0b;--bad:#ef4444;--info:#60a5fa}
*{box-sizing:border-box;margin:0}body{background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI",system-ui,sans-serif;padding:28px 20px}
main{max-width:820px;margin:0 auto}h1{font-size:24px;line-height:1.25}h2{font-size:15px;margin:30px 0 10px}.sub{color:var(--muted);margin-top:4px}
.paused{border:1.5px solid var(--warn);color:var(--warn);padding:10px 14px;margin-top:18px;border-radius:4px}
.stages{display:flex;flex-wrap:wrap;gap:6px;margin-top:18px;padding:0;list-style:none}.stages li{border:1.5px solid var(--border);border-radius:4px;padding:3px 10px;color:var(--muted);font-size:13px}
.stages .done{border-color:var(--good);color:var(--good)}.stages .now{border-color:var(--ink);color:var(--ink)}
.rows{list-style:none;padding:0;border:1px solid var(--border);border-radius:4px;background:var(--surface)}.rows li{display:flex;gap:14px;padding:10px 14px;border-top:1px solid var(--border)}.rows li:first-child{border-top:0}
.rows .text{flex:1;min-width:0;overflow-wrap:anywhere}.rows small{display:block;color:var(--muted);font-size:13px}.tag{flex:0 0 132px;font-size:13px;padding-top:1px}
.good{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}.info{color:var(--info)}.quiet{color:var(--muted)}
.counts{display:flex;flex-wrap:wrap;gap:4px 20px;margin-top:16px;font-size:16px;font-weight:600}
details{margin-top:8px}summary{cursor:pointer;color:var(--info);font-size:14px;padding:4px 0}summary:focus-visible{outline:2px solid var(--info)}details .rows{margin-top:6px}
footer{color:var(--muted);font-size:13px;margin-top:30px}@media(max-width:520px){.rows li{flex-direction:column;gap:2px}.tag{flex:none}}
"""


def _when(at: str) -> str:
    try:
        return dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().strftime("%d %b %H:%M")
    except ValueError:
        return at[:16]


def _cut(text: Any, limit: int = 400) -> str:
    plain = " ".join(str(text).split())
    return escape(plain if len(plain) <= limit else plain[: limit - 1].rstrip() + "…")


def _row(tag: str, colour: str, text: Any, small: Any = "") -> str:
    return f'<li><span class="tag {colour}">{escape(tag)}</span><span class="text">{_cut(text)}{f"<small>{_cut(small, 160)}</small>" if small else ""}</span></li>'


def _rows(items: list[str], empty: str, name: str, shown: int = 5) -> str:
    """The first few rows, with the rest folded. name keeps a fold open when the page reloads itself."""
    if not items:
        return f'<p class="sub">{escape(empty)}</p>'
    out = f'<ul class="rows">{"".join(items[:shown])}</ul>'
    if len(items) > shown:
        out += f'<details id="{name}"><summary>Show {len(items) - shown} more</summary><ul class="rows">{"".join(items[shown:])}</ul></details>'
    return out


def waiting(ledger: Ledger) -> list[tuple[str, str, str]]:
    """What only the person can settle: (what to do, what it's about, detail)."""
    state = ledger.state()
    out = [("Answer", r["question"], f"Asked by {r['from']}") for r in hq.requests_view(ledger.events()) if r["status"] == "waiting_for_you"]
    out += [("Agree or change", f"{traceability._key(r)}: {r['fields']['text']}", r["fields"].get("added_because", "")) for r in state.of_type("requirement", "proposed")]
    out += [("Approve change", c.get("title", ""), c.get("why", "")) for c in changes.view(ledger) if c["status"] == "open"]
    keys = {t["id"]: t["fields"] for t in state.of_type("test")}
    out += [("Check result", f"{keys.get(test, {}).get('key', '')}: {keys.get(test, {}).get('title', '')}", p["evidence"])
            for test, found in traceability.proposals(ledger).items() for p in found[-1:]]  # a newer result replaces an older one
    return out


def render(ledger: Ledger) -> str:
    state, events = ledger.state(), ledger.events()
    data = traceability.view(ledger)
    tests = {t["key"]: t for t in data["tests"]}
    total, proven = data["total"], data["counts"]["proven"]

    requirement_rows = []
    for row in sorted(data["rows"], key=lambda r: ORDER.index(r["status"])):
        why = [f"{key} relied on {', '.join(tests[key]['staleBecause'])}, which changed" for key in row["tests"] if tests[key]["staleBecause"]]
        why += [f"{key} couldn't run: {tests[key]['blockedBecause']}" for key in row["tests"] if tests[key]["blockedBecause"]]
        label, colour = STATES[row["status"]]
        if row["provenBy"] and row["status"] == "proven":
            label = f"Proven {proof.KINDS[row['provenBy']]}"
            if not row["proofNeeded"]:
                colour = "info"
                why.append("Nobody has said yet what kind of proof this needs")
        elif row["status"] == "partial":
            why.append(f"Passed {proof.KINDS[row['provenBy']]}, but needs proof {proof.KINDS[row['proofNeeded']]}")
        for key in row["tests"]:
            seen = tests[key]["review"]
            if seen and seen["current"] and seen["verdict"] == "issues":
                why.append(f"Reviewer's concern about {key}: {seen['notes']}")
        requirement_rows.append(_row(label, colour, f"{row['key']}: {row['text']}", "; ".join(why) or ", ".join(tests[k]["title"] for k in row["tests"])))

    now = gates.current_gate(state)
    stages = "".join(f'<li class="{"done" if g["id"] in state.gates_approved else "now" if g["id"] == now else ""}">{escape(str(g.get("title") or g["name"]))}</li>'
                     for g in gates.plan(state))
    asks = waiting(ledger)
    ask_rows = [_row(todo, "warn", text, small) for todo, text, small in asks]
    recent = []
    for item in cobuilder.summary(ledger, limit=15)["recent"]:
        check = item["kind"] == "test_result"
        good = item["status"] in ("pass", "ok")
        said = "Check passed: " if good else "Check couldn't run: " if item["status"] == "blocked" else "Check failed: "
        recent.append(_row(_when(item["at"]), "quiet" if good else "bad", said * check + item["title"], "" if check else item["summary"]))

    name = escape(str(state.meta.get("name") or ledger.root.name))
    headline = f"{proven} of {total} requirements proven" if total else "No agreed requirements yet"
    by_kind = [(k, sum(1 for r in data["rows"] if r["status"] == "proven" and r["provenBy"] == k)) for k in proof.KINDS]
    if proven:
        headline += ": " + ", ".join(f"{n} {proof.KINDS[k]}" for k, n in by_kind if n)
    counts = [f'<span class="{STATES[k][1]}">{data["counts"][k]} {STATES[k][0].lower()}</span>' for k in ORDER if data["counts"][k]]
    if asks:
        counts.insert(0, f'<span class="warn">{len(asks)} waiting for you</span>')
    checked = sum(1 for t in data["tests"] if t["review"] and t["review"]["current"])
    if data["tests"]:
        counts.append(f'<span class="quiet">{checked} of {len(data["tests"])} tests reviewed by someone else</span>')
    from . import facts

    known = facts.listing(ledger)
    if known["facts"]:
        counts.append(f'<span class="{"warn" if known["guesses"] else "quiet"}">{len(known["facts"]) - len(known["guesses"])} facts sourced, {len(known["guesses"])} guessed</span>')
    paused = '<p class="paused">Paused. Nothing new starts until you resume it.</p>' if hq.paused(events) else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="5">
<title>{name}: {headline}</title><style>{CSS}</style></head><body><main>
<h1>{name}</h1><p class="sub">{_cut(state.meta.get("aim", ""), 160)}</p>{paused}
<p class="counts">{"".join(counts)}</p>
<ul class="stages" aria-label="Stages">{stages}</ul>
<h2>Needs you</h2>{_rows(ask_rows, "Nothing right now.", "asks")}
<h2>{escape(headline)}</h2>{_rows(requirement_rows, "Requirements appear here once you agree to them.", "requirements", 8)}
<h2>Latest work</h2>{_rows(recent, "Nothing recorded yet.", "work")}
<footer>As of {dt.datetime.now().strftime("%d %b %Y, %H:%M:%S")}. Updates when the AI records something, not when a file is edited by hand.</footer>
</main><script>document.querySelectorAll("details").forEach(d=>{{d.open=sessionStorage.getItem(d.id)==="1";d.addEventListener("toggle",()=>sessionStorage.setItem(d.id,d.open?"1":"0"))}})</script></body></html>
"""


def write(ledger: Ledger) -> Path:
    target = ledger.root / PAGE
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_suffix(".tmp")
    draft.write_text(render(ledger), encoding="utf-8")
    draft.replace(target)  # the open page never reloads a half-written file
    return target.resolve()


def refresh(ledger: Ledger) -> None:
    """Keeps a page someone already opened current. It must never make the command that recorded something fail."""
    if (ledger.root / PAGE).exists():
        try:
            write(ledger)
        except Exception:  # noqa: BLE001
            pass
