"""How long a code writer keeps trying (effort.py): while attempts change what's wrong and spend stays under the cap."""
from buildanything import effort
from buildanything.ledger import Actor, Ledger


def spend(led, agent, usd, area="Electrical"):
    led.append(Actor.system("gateway"), "spend.recorded", agent=agent, area=area, tier="Standard", model="m", usd=usd, requests=1, input=1, output=1)


def test_a_writer_keeps_going_while_its_attempts_change_what_is_wrong(tmp_path):
    led = Ledger(tmp_path / "p")
    spend(led, "firmware", 5.0)                                   # spend before it started doesn't count
    work = effort.Effort(led, "firmware", cap_usd=1.0, max_tries=6)
    assert work.stop_reason() == ""
    work.tries = 3
    assert work.stop_reason([["pin A has no driver"], ["module x is missing"], ["build: y undefined"]]) == ""
    assert "same problems" in work.stop_reason([["build: y undefined", "z"], ["z", "build: y undefined"]])   # order doesn't matter
    assert work.stop_reason([[], []]) == ""                         # an empty list isn't a repeated refusal


def test_a_writer_stops_at_its_cost_cap_or_its_ceiling(tmp_path):
    led = Ledger(tmp_path / "p")
    work = effort.Effort(led, {"firmware", "software"}, cap_usd=1.0, max_tries=4)
    spend(led, "software", 0.6, area="Software")
    spend(led, "lead_electrical", 9.0)                              # other agents aren't this writer's spend
    assert work.stop_reason() == "" and round(work.spent(), 2) == 0.6
    spend(led, "firmware", 0.5)
    assert "cap" in work.stop_reason()
    capped = effort.Effort(led, "firmware", cap_usd=10.0, max_tries=4)
    capped.tries = 3
    assert not capped.last_attempt() and capped.stop_reason() == ""
    capped.tries = 4
    assert capped.last_attempt() and "attempts" in capped.stop_reason()


def test_the_first_attempt_runs_on_fast_and_a_refusal_moves_the_retry_to_standard(tmp_path):
    led = Ledger(tmp_path / "p")
    work = effort.Effort(led, "firmware", cap_usd=10.0)
    assert work.tier("firmware") == "Fast"
    work.tries = 1
    assert work.tier("firmware") == "Standard" and work.standard_from == 1
    work.tries = 2
    assert work.tier("firmware") == "Standard"
    assert [e["kind"] for e in led.events()] == ["effort.call", "effort.escalated"]   # one escalation per call
    work.tries = 3                                                  # Fast's refusal doesn't count as Standard repeating itself
    assert work.stop_reason([["same"], ["same"]]) == "" and "same problems" in work.stop_reason([["a"], ["same"], ["same"]])


def test_a_writer_fast_keeps_failing_starts_on_standard_and_tries_fast_again_later(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "p")

    def call(refused):
        work = effort.Effort(led, "firmware", cap_usd=10.0)
        first = work.tier("firmware")
        work.tries = 1
        if refused:
            work.tier("firmware")
        return first

    assert [call(True) for _ in range(effort.FAST_HISTORY)] == ["Fast"] * effort.FAST_HISTORY
    assert call(False) == "Standard"                                # three refused Fast tries in a row: skip Fast
    assert effort.fast_worth_trying(led, "software")                 # another writer keeps its own record
    for _ in range(effort.FAST_RETRY_EVERY - 1):                    # with the call above: FAST_RETRY_EVERY calls skipped Fast
        assert call(False) == "Standard"
    assert call(False) == "Fast"                                    # after enough calls, Fast gets another chance
    assert call(False) == "Fast"                                    # it passed, so the run of refusals is broken
    monkeypatch.setattr(effort, "ESCALATE", False)
    assert effort.Effort(led, "firmware").tier("firmware") is None   # switched off: the agent's own tier
