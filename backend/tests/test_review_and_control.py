"""A software check must be shown to fail on broken code, and the record says who reviewed each test."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from buildanything import traceability, viewer
from buildanything.engine import BuildAnythingEngine, EngineError

REQ = {"key": "R1", "text": "Adding two numbers gives their sum", "verification": "Run it", "added_because": "The point of the tool", "proof_needed": "software"}
TEST = {"covers": ["R1"], "title": "Sums", "owner": "Software", "procedure": "Run check.py", "pass_if": "2 and 3 give 5", "stage": "design", "proof": "software"}
MISTAKE = {"file": "app/add.py", "old": "a + b", "new": "a - b"}
THREE = [MISTAKE, {**MISTAKE, "new": "a * b"}, {**MISTAKE, "new": "b"}]


def _project(tmp_path: Path, check: str = "from add import add\nassert add(2, 3) == 5\n"):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project(name="Sum", aim="Add", scope="Software", gate_profile="advisory")["id"]
    led = eng.ledger(pid)
    (led.root / "app").mkdir()
    (led.root / "app/add.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (led.root / "app/check.py").write_text(check, encoding="utf-8")
    plan = eng.cobuilder_action(pid, "plan", {"requirements": [REQ], "tests": [TEST]})
    eng.confirm_records(pid, ids=[f["id"] for f in plan["filed"]], actor="cli")
    return eng, pid, led


def _verify(eng, pid, **more):
    return eng.cobuilder_action(pid, "verify", {"title": "Check", "command": [sys.executable, "check.py"], "cwd_rel": "app", "files": ["app"], **more})


def _propose(eng, pid, ran, outcome="passed"):
    return eng.tests_action(pid, "propose_result", {"test_key": "T1", "outcome": outcome, "evidence": "Ran check.py", "evidence_events": [ran["eventId"]]})


def test_a_pass_needs_a_check_that_can_fail(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    for planted in ([], [MISTAKE], [MISTAKE, MISTAKE, MISTAKE]):
        with pytest.raises(EngineError, match=f"broken code {min(1, len(planted))} of 3 times"):
            _propose(eng, pid, _verify(eng, pid, mistakes=planted))
    ran = _verify(eng, pid, mistakes=THREE)
    assert ran["control"]["caught"] and not ran["control"]["missed"]
    assert (led.root / "app/add.py").read_text(encoding="utf-8").count("a + b") == 1  # the real file is untouched
    assert _propose(eng, pid, ran)["recorded"]
    assert traceability.view(led)["rows"][0]["status"] == "proven"


def test_a_check_that_cannot_fail_does_not_count(tmp_path: Path) -> None:
    eng, pid, _led = _project(tmp_path, check="from add import add\nadd(2, 3)\n")
    ran = _verify(eng, pid, mistake=MISTAKE)
    assert ran["ok"] and not ran["control"]["caught"] and "still passes" in ran["control"]["missed"][0]["why"]
    with pytest.raises(EngineError, match="shown to fail"):
        _propose(eng, pid, ran)


def test_a_failure_needs_no_mistake(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path, check="from add import add\nassert add(2, 3) == 6\n")
    assert _propose(eng, pid, _verify(eng, pid), "failed")["recorded"]
    assert traceability.view(led)["rows"][0]["status"] == "failed"


def test_unfair_mistakes_are_refused(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    (led.root / "other.py").write_text("x = 1\n", encoding="utf-8")
    before = len(led.events())
    for more, why in [({"mistake": {**MISTAKE, "new": "a +"}}, "syntax"), ({"mistake": {**MISTAKE, "old": "nope"}}, "exactly once"),
                      ({"mistake": {"file": "other.py", "old": "1", "new": "2"}}, "isn't one of the files"),
                      ({"mistake": {**MISTAKE, "new": "a + b"}}, "changes nothing"),
                      ({"mistake": MISTAKE, "command": [sys.executable, str(led.root / "app" / "check.py")]}, "real project")]:
        with pytest.raises(EngineError, match=why):
            _verify(eng, pid, **more)
    assert len(led.events()) == before
    hidden = _verify(eng, pid, files=["app/add.py"], mistake=MISTAKE)
    assert not hidden["control"]["caught"] and "not listed" in hidden["control"]["why"]


def test_reviews_name_the_reviewer_and_lapse_when_the_test_changes(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    read = eng.tests_action(pid, "to_review", {"test_keys": ["T1"]})["tests"][0]
    assert read["pass_if"] == TEST["pass_if"] and read["requirements"] == {"R1": REQ["text"]}
    ok = {"code": read["code"], "test_key": "T1", "by": "fresh reviewer", "model": "Model A", "same_vendor": True, "verdict": "issues", "notes": "Only one pair of numbers is tried."}
    assert traceability.view(led)["tests"][0]["review"] is None and "0 of 1 tests reviewed" in viewer.render(led)
    for change, why in [({"by": ""}, "who reviewed"), ({"same_vendor": None}, "who reviewed"), ({"by": "cobuilder"}, "own test"), ({"notes": ""}, "what's wrong"), ({"verdict": "fine"}, "verdict"), ({"code": ""}, "to_review")]:
        with pytest.raises(EngineError, match=why):
            eng.tests_action(pid, "review", {**ok, **change})
    seen = eng.tests_action(pid, "review", ok)["tests"][0]["review"]
    assert seen["current"] and (seen["by"], seen["model"], seen["same_vendor"]) == ("fresh reviewer", "Model A", True)
    html = viewer.render(led)
    assert "1 of 1 tests reviewed" in html and "Only one pair of numbers is tried." in html
    assert traceability.view(led)["rows"][0]["status"] == "not_tested"  # a review is advice, never a result
    from buildanything import changes
    from buildanything.ledger import Actor
    req = led.state().of_type("requirement", "confirmed")[0]["id"]
    changes._apply(led, {"number": 1, "kind": "requirement", "target": req, "why": "Clearer", "details": {"text": "Adding any two numbers gives their exact sum"}}, Actor.human())
    assert not traceability.view(led)["tests"][0]["review"]["current"]
    with pytest.raises(EngineError, match="as it stands now"):  # the reviewer read the old wording
        eng.tests_action(pid, "review", ok)


def test_an_outside_review_opens_a_change_for_the_person_but_never_decides_it(tmp_path: Path) -> None:
    from buildanything.ledger import LedgerError

    eng, pid, led = _project(tmp_path)
    req = led.state().of_type("requirement", "confirmed")[0]["id"]
    cid = eng.changes_action(pid, "propose", {"title": "Clearer", "why": "It was vague", "kind": "requirement", "target": req, "details": {"text": "Adding any two numbers gives their sum"}}, actor="cli")["change"]
    with pytest.raises(LedgerError, match="review hasn't finished"):
        eng.changes_action(pid, "approve", {"change_id": cid}, actor="cli")
    ok = {"code": eng.changes_action(pid, "list")["changes"][0]["code"], "change_id": cid, "by": "fresh reviewer", "model": "Model A", "same_vendor": True, "recommendation": "approve", "summary": "It says what the test checks."}
    for change, why in [({"by": "cli"}, "can't review"), ({"model": ""}, "who reviewed"), ({"recommendation": "caution"}, "name the risks"), ({"recommendation": "fine"}, "filled in"), ({"summary": " "}, "summary"), ({"code": "guessed"}, "they read")]:
        with pytest.raises((LedgerError, EngineError), match=why):
            eng.changes_action(pid, "review", {**ok, **change})
    seen = eng.changes_action(pid, "review", ok)["changes"][0]
    assert seen["status"] == "open" and seen["review"]["by"] == "fresh reviewer"
    eng.changes_action(pid, "approve", {"change_id": cid}, actor="cli")
    assert led.state().of_type("requirement", "confirmed")[0]["fields"]["text"] == "Adding any two numbers gives their sum"


def test_a_planted_mistake_that_got_through_is_not_forgotten(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path, check="from add import add\nassert add(2, 2) == 4\n")
    ran = _verify(eng, pid, mistakes=[*THREE[:1], *THREE[2:], {**MISTAKE, "new": "0"}, {**MISTAKE, "new": "a * b"}])
    assert [t["new"] for t in ran["control"]["missed"]] == ["a * b"] and "Missed 1 of 4" in ran["control"]["why"]
    quiet = _verify(eng, pid, mistakes=[THREE[0], THREE[2], {**MISTAKE, "new": "0"}])  # leaving it out doesn't hide it
    with pytest.raises(EngineError, match="got through: app/add.py"):
        _propose(eng, pid, quiet)
    (led.root / "app/check.py").write_text("from add import add\nassert add(2, 2) == 4 and add(2, 3) == 5\n", encoding="utf-8")
    assert _propose(eng, pid, _verify(eng, pid, mistakes=THREE))["recorded"]


def test_a_harmless_mistake_can_be_explained_and_shows_in_the_result(tmp_path: Path) -> None:
    eng, pid, led = _project(tmp_path)
    ran = _verify(eng, pid, mistakes=[*THREE, {**MISTAKE, "new": "b + a"}])
    said = {"test_key": "T1", "outcome": "passed", "evidence": "Ran check.py", "evidence_events": [ran["eventId"]]}
    assert eng.tests_action(pid, "propose_result", {**said, "harmless": "Adding in the other order gives the same sum."})["recorded"]
    assert "got through" in traceability.view(led)["tests"][0]["result"]["evidence"]


def test_a_broken_copy_that_fails_for_another_reason_is_not_caught(tmp_path: Path) -> None:
    eng, pid, _led = _project(tmp_path, check="from add import add\nimport sys\nif add(2, 3) != 5:\n    sys.exit('FAIL: wrong sum')\n")
    crash = {**MISTAKE, "new": "a + nothing"}
    ran = _verify(eng, pid, mistakes=[*THREE, crash], fails_with="FAIL")
    assert [t["new"] for t in ran["control"]["missed"]] == ["a + nothing"] and "NameError" in ran["control"]["missed"][0]["why"]
    assert _propose(eng, pid, ran)["recorded"]  # three real catches; the crash says nothing either way


def test_mistakes_can_be_planted_without_a_project(tmp_path, capsys) -> None:
    from buildanything.cli import main

    work = tmp_path / "work"
    work.mkdir()
    (work / "age.py").write_text("def young(age):\n    return age < 30\n\n\ndef old(age):\n    return age > 60\n", encoding="utf-8")
    (work / "check.py").write_text("from age import old, young\nassert young(29) and not young(30)\nassert old(90)\n", encoding="utf-8")
    ask = {"command": [sys.executable, "check.py"], "files": ["age.py", "check.py"], "mistakes": [{"file": "age.py", "old": "age < 30", "new": "age <= 30"}]}

    def run(params):
        code = main(["--data-dir", str(tmp_path / "data"), "mistakes", "--root", str(work), "--params", json.dumps(params)])
        said = capsys.readouterr()
        return code, said.out + said.err

    assert run(ask)[0] == 0
    code, said = run({**ask, "mistakes": [*ask["mistakes"], {"file": "age.py", "old": "age > 60", "new": "age >= 60"}]})
    assert code == 1 and [m["new"] for m in json.loads(said)["missed"]] == ["age >= 60"]
    assert "each as a list" in run({**ask, "files": []})[1]
    assert "isn't in" in run({**ask, "files": ["../age.py"]})[1]
    assert "age < 30" in (work / "age.py").read_text(encoding="utf-8") and not (tmp_path / "data").exists()


@pytest.mark.parametrize("name, code", [("age.py", "def young(age):\n    return age < 30\n"), ("age.html", "<html><script>\nconst young = age < 30;\n</script></html>\n")])
def test_a_check_that_only_searches_the_code_is_not_fooled_into_counting(tmp_path, name, code) -> None:
    from buildanything import control

    (tmp_path / name).write_text(code, encoding="utf-8")
    (tmp_path / "check.py").write_text(f"assert 'age < 30' in open({name!r}).read()\n", encoding="utf-8")
    ask = {"command": [sys.executable, "check.py"], "files": [name, "check.py"], "mistakes": [{"file": name, "old": "age < 30", "new": "age <= 30"}]}
    found = control.check(tmp_path, ask)
    assert not found["caught"] and "only looks for text" in found["missed"][0]["why"]
    if name == "age.py":
        (tmp_path / "check.py").write_text("from age import young\nassert young(29) and not young(30)\n", encoding="utf-8")
        assert control.check(tmp_path, ask)["caught"]
        (tmp_path / "check.py").write_text("from age import young\nassert young(29)\n", encoding="utf-8")
        assert control.check(tmp_path, ask)["missed"][0]["why"] == control.SLIPPED
