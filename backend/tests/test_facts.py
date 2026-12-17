"""Outside facts are sourced only when code finds the quote and the number, and no test passes on a guess."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from buildanything import citations, facts, traceability, viewer
from buildanything.engine import BuildAnythingEngine, EngineError

SHEET = "Microphone data\nSleep Current   ISLEEP   fCLOCK ≤ 250 kHz   -   80   µA\nSupply Current IDD 620 700 µA, or 1,024 in total\n" + "Other text. " * 20
REQ = {"key": "R1", "text": "The sleeping ring draws at most 100 µA", "verification": "Add up the parts", "added_because": "Battery life", "proof_needed": "design"}
TEST = {"covers": ["R1"], "title": "Sleep budget", "owner": "Electrical", "procedure": "Add up every part", "pass_if": "At most 100", "metric": "Current", "unit": "µA", "max": 100, "stage": "design", "proof": "design"}


def _project(tmp_path: Path):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Ring", aim="Sleep", scope="Electronics", gate_profile="advisory")["id"]
    led = eng.ledger(pid)
    (led.root / "mic.txt").write_text(SHEET, encoding="utf-8")
    (led.root / "sum.py").write_text("print('Current 85')\n", encoding="utf-8")
    plan = eng.cobuilder_action(pid, "plan", {"requirements": [REQ], "tests": [TEST]})
    eng.confirm_records(pid, ids=[f["id"] for f in plan["filed"]], actor="cli")
    return eng, pid, led


GOOD = {"says": "The microphone's typical sleep current", "value": 80, "unit": "uA", "source": "mic.txt", "quote": "Sleep Current ISLEEP fCLOCK ≤ 250 kHz - 80 µA"}


def test_a_quote_and_its_number_must_be_in_the_source(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    before = len(led.events())
    for change, why in [({"value": 5}, "doesn't contain 5"), ({"quote": "Sleep Current is typically 5 µA"}, "isn't in that source"), ({"source": "none.txt"}, "none.txt couldn't be opened"), ({"source": "../x.txt"}, "couldn't be opened"),
                        ({"source": ""}, "both source and quote"), ({"quote": "80 µA"}, "too short"), ({"value": 25}, "doesn't contain 25"), ({"source": "http://127.0.0.1/x"}, "couldn't be opened"), ({"says": "x"}, "what the fact is")]:
        with pytest.raises(EngineError, match=why):
            eng.facts_action(pid, "add", {**GOOD, **change})
    assert len(led.events()) == before
    fact = eng.facts_action(pid, "add", GOOD)
    assert (fact["key"], fact["status"]) == ("F1", "sourced")
    assert eng.facts_action(pid, "add", {**GOOD, "says": "Total current drawn", "value": 1024, "quote": "700 µA, or 1,024 in total", "unit": "mA"})["warnings"]
    hit = eng.facts_action(pid, "find", {"source": "mic.txt", "words": "sleep current"})
    assert hit["found"] == 1 and "80 µA" in hit["passages"][0]
    assert eng.facts_action(pid, "find", {"source": "mic.txt", "words": "warp"})["found"] == 0


def test_a_search_takes_several_words_and_keeps_table_columns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng, pid, led = _project(tmp_path)
    hit = eng.facts_action(pid, "find", {"source": "mic.txt", "words": ["warp", "Supply  Current"]})
    assert hit["found"] == 1 and "620" in hit["passages"][0]
    (led.root / "blocked.txt").write_text("Access denied. Please prove you are human.", encoding="utf-8")
    assert "may have blocked" in eng.facts_action(pid, "find", {"source": "blocked.txt", "words": "sleep"})["note"]
    with pytest.raises(EngineError, match="words to look for"):
        eng.facts_action(pid, "find", {"source": "mic.txt", "words": []})
    table = "   Parameter       Min   Typ   Max   Units\n" + "   Filler\n" * 10 + "   Sleep Current   -     80          µA\n"
    (led.root / "mic.pdf").write_bytes(b"%PDF-")
    monkeypatch.setattr(citations, "pdf_text", lambda raw, columns: table + "\fSleep Current - 80 µA and more plain text")
    heading, *_rest, row = eng.facts_action(pid, "find", {"source": "mic.pdf", "words": "sleep current"})["passages"][0].split("\n")
    assert heading.index("Typ") == row.index("80")
    with pytest.raises(EngineError, match="separate facts"):
        eng.facts_action(pid, "add", {**GOOD, "value": "80/235"})
    assert eng.facts_action(pid, "add", {**GOOD, "value": "80"})["value"] == 80


def test_web_pages_are_read_the_same_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng, pid, _led = _project(tmp_path)
    monkeypatch.setattr(citations, "fetch_page", lambda url, columns: ("Mic", SHEET))
    assert eng.facts_action(pid, "add", {**GOOD, "source": "https://example.com/mic"})["status"] == "sourced"


def test_a_paper_result_cannot_rest_on_a_guess(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    ran = eng.cobuilder_action(pid, "verify", {"title": "Sum", "command": [sys.executable, "sum.py"], "files": ["sum.py"]})["eventId"]
    result = {"test_key": "T1", "value": 85, "evidence": "Added up the parts", "evidence_events": [ran]}
    with pytest.raises(EngineError, match="in why"):
        eng.facts_action(pid, "add", {"says": "The microphone's sleep current", "value": 5, "unit": "µA"})
    eng.facts_action(pid, "add", {"says": "The microphone's sleep current", "value": 5, "unit": "µA", "why": "From memory; the datasheet settles it."})
    assert "0 facts sourced, 1 guessed" in viewer.render(led)
    for given, why in [({}, "outside facts it rests on"), ({"facts": ["F1"]}, "can't pass on a guess"), ({"facts": ["F9"]}, "no fact F9"), ({"facts": "F1"}, "must be a list")]:
        with pytest.raises(EngineError, match=why):
            eng.tests_action(pid, "propose_result", {**result, **given})
    eng.facts_action(pid, "add", {**GOOD, "key": "F1"})
    assert eng.facts_action(pid, "list")["guesses"] == []
    assert eng.tests_action(pid, "propose_result", {**result, "facts": ["F1"]})["recorded"]
    assert traceability.view(led)["tests"][0]["state"] == "passed"
    eng.facts_action(pid, "add", {"key": "F1", "says": GOOD["says"], "value": 80, "unit": "uA", "why": "That datasheet was for another part."})
    test = traceability.view(led)["tests"][0]
    assert test["state"] == "retest" and test["staleBecause"] == ["fact F1"]


def test_a_failing_paper_result_needs_no_facts(tmp_path: Path) -> None:
    eng, pid, _led = _project(tmp_path)
    eng.tests_action(pid, "propose_result", {"test_key": "T1", "value": 500, "evidence": "Added up the parts"})


def test_a_waiting_result_lapses_when_its_fact_changes(tmp_path: Path) -> None:
    _eng, _pid, led = _project(tmp_path)
    from buildanything.ledger import Actor

    ai = Actor.agent("cobuilder")
    facts.add(led, GOOD, ai)
    waiting = traceability.propose_result(led, "T1", 85, "", "Added up the parts", [], ai, facts_used=["F1"])
    facts.add(led, {**GOOD, "key": "F1", "value": 250}, ai)
    with pytest.raises(traceability.TraceError, match="fact F1 changed"):
        traceability.accept_proposal(led, waiting, Actor.human())
