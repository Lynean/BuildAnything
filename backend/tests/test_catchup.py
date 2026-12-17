"""Each round starts from what changed since the department last reported (catchup.py), not from its old messages."""
from buildanything import catchup, headquarters as hq
from buildanything.ledger import Actor, Ledger

SYS = Actor.system("t")


def report(led, dept, text, kind="PARTIAL"):
    led.append(SYS, "report.filed", department=dept, command="TASK", type=kind, for_person=text, done=[], needs=[])


def test_a_department_that_said_it_was_waiting_sees_the_answer_arrive(tmp_path):
    """Mechanical replied "still waiting" 20 times on 2026-12-07 after what it waited for had arrived."""
    led = Ledger(tmp_path / "p")
    assert "first report" in catchup.changes(led.events(), "Mechanical")["since"]
    led.append(SYS, "request.raised", id="r1", sender="Mechanical", to="Electrical", question="Battery size?", why="bay")
    led.append(SYS, "ci.result", stage="Bench:board", key="k1", ok=False, problems=["imu"], ran=True)
    led.append(SYS, "request.raised", id="r0", sender="Software", to="Electrical", question="Not ours", why="")
    report(led, "Mechanical", "Still waiting on Electrical for the battery size.")
    assert catchup.changes(led.events(), "Mechanical")["changes"] == ["Nothing that concerns you has changed."]

    led.append(SYS, "request.answered", id="r1", answer="2S 1000 mAh, 70 x 35 x 18 mm", outcome="DONE")
    led.append(SYS, "request.answered", id="r0", answer="other", outcome="DONE")          # not Mechanical's request
    report(led, "Electrical", "Battery chosen.", "DONE")
    led.append(SYS, "ci.result", stage="Bench:board", key="k2", ok=True, problems=[], ran=True)
    led.append(SYS, "ci.result", stage="HostTests:board", key="k3", ok=True, problems=[], ran=True)
    led.append(SYS, "change.proposed", id="c1", number="7", title="Wider bay", why="", type="design", target="t", details={})
    led.append(Actor.human("o"), "change.approved", id="c1", reason="ok")
    led.append(SYS, "firmware.generated", device="board", files=["src/mid/a.cpp", "src/mid/a.h"], ok=True, ran=True, scope="lower")
    led.append(Actor.human("o"), "command.person", department="Mechanical", type="RECHECK", reason="Check the bay again")
    lines = catchup.changes(led.events(), "Mechanical")["changes"]
    text = "\n".join(lines)

    assert "you sent to Electrical (Battery size?) was answered: 2S 1000 mAh" in text and "Not ours" not in text
    assert "Electrical reported DONE: Battery chosen." in text
    assert "Bench board now passes" in text and "HostTests board passes" in text
    assert "Change 7 (Wider bay) was approved" in text and "New lower code for board: 2 files" in text
    assert "The person sent you RECHECK: Check the bay again" in text

    report(led, "Mechanical", "Done.", "DONE")                     # a new report starts the next catch-up from here
    assert catchup.changes(led.events(), "Mechanical")["changes"] == ["Nothing that concerns you has changed."]


def test_the_catch_up_is_first_in_a_department_s_state_and_stays_short(tmp_path):
    led = Ledger(tmp_path / "p")
    led.append(Actor.human("o"), "project.created", name="P", aim="A", scope="S")
    report(led, "Software", "Started.")
    for i in range(catchup.MAX_LINES + 10):
        report(led, "Electrical", f"Update {i}")
    state = hq._department_state(led, "Software", None)
    assert list(state)[0] == "since_your_last_report"
    changes = state["since_your_last_report"]["changes"]
    assert len(changes) == catchup.MAX_LINES + 1 and "left out: 10" in changes[0] and changes[-1].endswith(f"Update {catchup.MAX_LINES + 9}")
