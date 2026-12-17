"""The owner's tool-matching design, piloted on Electrical (toolmatch.py): plan needs from the task, match tools by code."""
from pathlib import Path

import pytest

from buildanything import protocol, toolmatch
from buildanything.engine import BuildAnythingEngine
from buildanything.ledger import Actor, Ledger


def propose_net(name: str) -> str:
    """Add one net to the connection list. More detail here."""
    return f"net {name}"


async def write_firmware(device: str) -> dict:
    """Write a board's drivers and middleware."""
    return {"written": device}


def look_up_project(what: str) -> str:
    """Look something up in the project."""
    return what


def read_limits(part: str) -> str:
    """Read a part's absolute maximum ratings."""
    return f"limits of {part}"


@pytest.fixture(autouse=True)
def pilot_on(monkeypatch):
    monkeypatch.setattr(toolmatch, "ENABLED", True)


class Hosted:  # stands in for a hosted tool such as web search, which isn't a Python function
    name = "web_search"


TOOLS = [propose_net, write_firmware, look_up_project, read_limits, Hosted()]
NAMES = [toolmatch.name_of(t) for t in TOOLS]


def test_code_matches_the_planned_tool_names_and_lists_what_nothing_covers():
    needs = toolmatch.Needs(needs=[
        toolmatch.Need(what="wire the IMU", tools=["propose_net"]),
        toolmatch.Need(what="check ratings", tools=["Read-Limits"]),          # case and punctuation don't matter
        toolmatch.Need(what="write the driver", tools=["write_firmwre"]),      # a close spelling
        toolmatch.Need(what="simulate the regulator", tools=["spice_sim"]),    # no such tool
        toolmatch.Need(what="decide the layout", tools=[]),
    ], missing=["thermal analysis"])
    chosen, missing = toolmatch.match(needs, NAMES)
    assert chosen == {"propose_net", "read_limits", "write_firmware"}
    assert missing == ["thermal analysis", "simulate the regulator", "decide the layout"]
    assert toolmatch.index([propose_net])[0] == {"name": "propose_net", "does": "Add one net to the connection list."}


class Planner:
    def __init__(self, needs=None, fail=False):
        self.needs, self.fail, self.calls = needs, fail, []

    async def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("model down")
        return self.needs


@pytest.mark.asyncio
async def test_electrical_gets_the_tools_its_task_needs_and_can_still_reach_the_rest(tmp_path):
    led = Ledger(tmp_path / "p")
    planner = Planner(toolmatch.Needs(needs=[toolmatch.Need(what="wire it", tools=["propose_net"])], missing=["route the PCB"]))
    tools = await toolmatch.narrow(led, planner, "Electrical", "Wire the IMU to the XIAO", TOOLS)
    names = [toolmatch.name_of(t) for t in tools]
    assert names == ["propose_net", "look_up_project", "web_search", "use_other_tool"]   # picked, always-on, hosted, the rest
    assert planner.calls[0]["agent"] == "tool_matcher" and planner.calls[0]["tools"] == []
    assert planner.calls[0]["values"]["capabilities"][0]["name"] == "propose_net"       # names and one line each, no schemas
    other = tools[-1]
    assert "write_firmware" in other.__doc__ and "read_limits" in other.__doc__
    assert await other("read_limits", '{"part": "BNO085"}') == "limits of BNO085"
    assert await other("write_firmware", '{"device": "xiao"}') == {"written": "xiao"}  # async tools are awaited
    assert "error" in await other("nope") and "error" in await other("read_limits", '{"wrong": 1}') and "error" in await other("read_limits", "[1]")
    logged = [e["data"] for e in led.events() if e["kind"] == "tools.matched"][0]
    assert logged["ok"] and logged["offered"] == 5 and logged["missing"] == ["route the PCB"]


@pytest.mark.asyncio
async def test_other_departments_failures_and_the_switch_keep_the_full_list(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "p")
    planner = Planner(toolmatch.Needs())
    assert await toolmatch.narrow(led, planner, "Mechanical", "Fix the bay", TOOLS) == TOOLS and not planner.calls
    assert await toolmatch.narrow(led, Planner(fail=True), "Electrical", "Wire it", TOOLS) == TOOLS
    assert [e["data"]["ok"] for e in led.events() if e["kind"] == "tools.matched"] == [False]
    monkeypatch.setattr(toolmatch, "ENABLED", False)
    assert await toolmatch.narrow(led, planner, "Electrical", "Wire it", TOOLS) == TOOLS and not planner.calls


@pytest.mark.asyncio
async def test_a_real_electrical_round_runs_the_planner_first_and_mechanical_does_not(tmp_path: Path, monkeypatch):
    eng = BuildAnythingEngine(root=tmp_path)
    pid = eng.create_project("Duck", aim="Walk", actor="owner")["id"]
    calls = []

    class Recording:
        async def run(self, **kwargs):
            calls.append((kwargs["agent"], [toolmatch.name_of(t) for t in kwargs["tools"]]))
            if kwargs["agent"] == "tool_matcher":
                return toolmatch.Needs(needs=[toolmatch.Need(what="look things up", tools=["look_up_project"])])
            return protocol.Report(type="DONE", done=["ok"], not_checked=[], provisional=[], needs=[], can_give_now=[], risk="",
                                   severity="none", safety=False, for_person="Done.", details="")

    eng.gateway = lambda _led: Recording()  # type: ignore[method-assign]
    await eng.talk_department(pid, "Electrical", "Check the IMU wiring", actor="owner")
    await eng.talk_department(pid, "Mechanical", "Check the bay", actor="owner")
    agents = [a for a, _ in calls]
    assert agents[0] == "tool_matcher" and agents[1] == "lead_electrical" and "tool_matcher" not in agents[2:]
    full = next(t for a, t in calls if a == "lead_mechanical")
    assert "use_other_tool" not in full
    electrical = calls[1][1]
    assert "look_up_project" in electrical and (len(electrical) < 12 or "use_other_tool" in electrical)
