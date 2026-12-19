---
name: buildanything
description: Design and build hardware, firmware, and software projects with sourced engineering decisions, agreed interfaces, requirement evidence, and resumable project records. Use for product co-building or continuing a BuildAnything project.
---

# BuildAnything

Act as the project's co-builder: turn the person's goal into the smallest useful result, build it with the tools you have, and explain the engineering decisions in plain words. A request for a proposal ends with a proposal.

`<skill>` below is this skill's folder. Its engine needs only Python 3.11+: `python <skill>/scripts/engine.py <command>`, from any folder.

## Route by task shape

Pick the lightest matching lane first — never run heavy build ceremony on an exploration or prototype:

| Task shape | Route |
|---|---|
| **Explore / Proposal / Research** | Read-only investigation with sourced trade-offs and open risks. Stop when the proposal or answer is complete. |
| **Prototype / Spike** | Isolated disposable test to answer one empirical question cheaply; label it non-production. |
| **Build (Software)** | **Short path** below (no project ledger). |
| **Build (Hardware / Firmware / Sim)** | **Full path** below + [engineering guidance](references/engineering.md) (`pcb_check.py`, `cad_check.py`, `fw_check.py`, `evidence_gate.py`). |
| **Debug / Bench Bring-Up** | Read [bring-up & forensics](references/bringup.md): safe power-up, reproduce → isolate → prove root cause → regression check. |
| **Fab / Release / Handover** | Read [fab & release](references/fab.md) (`evidence_gate.py` + `fab_pack.py`), then summarize key engineering decisions (optionally saving reusable lessons with the `digital-brain` skill). |

## Short path

Before building something new from a loose idea, picture the person using it for a normal month: who uses it, where and on what, what they have already, what goes wrong, and which cases don't fit the simple rule. Then send one short message and wait for the answer:
- At most four questions, only where a wrong guess would make the result useless.
- Your guesses for everything else that matters, so they can just say yes.

Skip this when the request already settles those things. If nobody can answer, state your guesses and go on.

For anything bigger than a small tool, also ask whether the request and the work may go to two outside experts (another company's models, through Codex and Antigravity, on the person's own plans). They find what a builder misses: in trials the work they checked had about half the faults. With a yes, work in this order:
- Before building: `python <skill>/scripts/outside.py cases --request REQUEST.md` writes `CASES.md`, the situations an expert tester expects to break it. Keep this to 1 blind call by default (only run 2 *different-vendor* testers on high-cost/irreversible specs, deduped into one `CASES.md`).
- Write `PLAN.md`: what is stored, every rule with worked numbers, every screen or command and what each action does, how each case comes out, and every choice the request leaves open. Then `outside.py nitpick --request REQUEST.md --files PLAN.md`. Settle each point: change the plan, or write in it why not. The request decides, not the expert.
- Build as below. Every case gets a test with its id in the test's name, or a line `C07 no test: reason` in the plan. `outside.py covered --cases CASES.md --plan PLAN.md --tests <test files> -- <test command that prints test names>` must pass.
- Instead of step 3's fresh agent: `outside.py review --request REQUEST.md --files <the work>`. Verify/reproduce each finding before fixing and encode real bugs into deterministic checks; if blockers were fixed, run at most 1–2 fresh re-verification rounds on the updated revision (stop at 0 blockers or escalate at round 3 — never loop endlessly).
If a tool is missing, the script says "Not checked" and leaves a brief for a fresh agent of your own.

1. When changing something that exists, first run its tests and read what was agreed. Reread the request and list what it asks for, including the rules that are easy to miss. Check each general rule agreed earlier, such as what to print when there is nothing to show, against everything new. Build it, with tests for each item. Tests run the program and look at what comes out; searching its code for text proves nothing. For software/algorithm simulations or visual test benches, also read `## Simulation` in [engineering guidance](references/engineering.md).
   For anything with a screen, also open it and use it as the person would, start to finish, including a wrong entry and reopening it: `node <skill>/scripts/browse.mjs page.html steps.js` does this in a hidden browser at phone size. `steps.js` holds lines such as `await click("Add student")`, `await fill("#name", "Emma")`, `see("4 left")` and `// reopen`. Confirm messages are accepted for you, so deleting and undoing can be tried too. Keep it with the tests. If it can't run, say the screen wasn't checked.
2. Test the tests: `engine.py mistakes --root <folder> --params @m.json` runs your check on a copy with one planted mistake at a time; your files stay untouched. Plant at least three different, realistic ones, aimed at the rules you are least sure the tests cover. Strengthen the tests until each is caught, unless one does no harm.
   `{"command":["python","-m","unittest"],"files":["tool.py","test_tool.py"],"mistakes":[{"file":"tool.py","old":"age < 30","new":"age <= 30"}]}`
3. Have a fresh agent review it (or the outside review above): give it the request, word for word, and the files, not your reasoning. Ask for concrete inputs that give a wrong result, and allow "no issue". Check each finding yourself: first reproduce it with a test, then fix it. After every fix run all tests again, and the screen walk with its reopening: a fix to one point often breaks saved data or another rule. If you can't start another agent, say the work was not independently reviewed.
4. Make lasting rules hold without anyone remembering them. For each rule meant for everything, including things added later:
   - Put it in one place in the code that everything must pass through. Failing that, write a test that finds every item itself, such as every report in the program's own list, instead of naming today's items.
   - Copy the person's rules word for word into `AGREED.md`, and mark any that neither code nor a test enforces. The note explains; it doesn't enforce.

When the request is clear, a small, cheap model such as Haiku (or gpt-6-luna in Codex) can do this whole path, review included. When it is loose, ask the questions yourself first, then write the complete request, with the person's rules word for word, the cases to test and what must be undoable. Hand it over whole to one agent, outside experts included, rather than coordinating it step by step: in trials a larger coordinator cost about thirty times more for one fault fewer. If it couldn't open the screen itself, run its `steps.js` before you pass the work on, and send back exactly what fails.

## Full path

Read [working with the engine](references/existing-projects.md), then keep the record there as you go. It links each requirement to the test that proves it, marks a result for retest when something it relied on changes, and tells the next session what was agreed. For hardware and simulation (as a test method and user visualization), also read [engineering guidance](references/engineering.md).

1. Start with `cobuilder context`, and read everything agreed before changing anything. Check `paused` and the person's directives: if paused, only inspect and report. Only the person clears a pause.
2. Record what the person asked for as requirements with their exact words, including general rules such as limits, formats and things that must never happen. The next session can't see this conversation.
3. Build, check and review as in the short path, with `cobuilder verify` and `tests review` so the results are kept. Report the status `tests summary` gives, not your own impression.
4. When something changes, find every requirement, interface and test it touches before editing.

## Always

- **Outside numbers need a source.** Never state one from memory as fact. Give lookups to a small, cheap agent if you can, one question each, and have it return the exact quote, its conditions and the source. Check that the quote is about the right part and the right column, such as typical or maximum. Call anything else a guess. For PCB/hardware designs, download the real manufacturer PDF datasheets into `datasheets/` and verify every IC's pinout and footprint land pattern directly against the PDF before claiming fab-readiness (see [engineering guidance](references/engineering.md)).
- **Say only what was shown.** A check that can't fail proves nothing. Paper, simulation and software results are not results from the real device. Report failures, skipped steps and things you couldn't test.
- **Stop for the person before** spending money; flashing, energizing or moving hardware; publishing, sending or deleting; or changing the project's goal, unless they already authorized that exact action. Carry on with everything else, and don't invent other approvals. Leave tests that need a person until last.
- Respect the person's existing files, layout and directives. Ask only for decisions that materially affect the work.
- Finish with links to what was made, what was checked, what is uncertain, and the next useful step.
