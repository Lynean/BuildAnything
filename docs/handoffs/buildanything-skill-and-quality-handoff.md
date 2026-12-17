# BuildAnything skill and quality handoff

Prepared 15 December 2026. Workspace: `C:/Leisure/BuildAnything`.

## Status update, later on 15 December 2026 (read this first)

This section replaces anything below that disagrees with it. The rest is kept as the original research and reasoning.

**Direction, confirmed by the owner.** The skill replaces the app. The person talks to the AI and opens a small page only to see what is going on. The AI stops for the person only before spending money, flashing or moving hardware, publishing or deleting, or changing the goal. Work in this repository only; for Block IDE and BitLLM, suggest changes with evidence and do not edit them.

**Built since the original handoff**

| What | Where |
| --- | --- |
| Skill and engine are one package, running on plain Python 3.11+ with nothing installed | `skills/package.py`, `skills/buildanything/scripts/engine.py`, `backend/buildanything/extras.py`, `schema.py` |
| Requirements and tests filed with no model call | `cobuilder plan` in `cobuilder.py` |
| A result stops counting when what it relied on changes; only checks that name their files count | `evidence.py`, `traceability.py`, `autoconfirm.py` |
| Each requirement states the proof it needs and each test the proof it gives; weaker proof shows as `partial` | `proof.py` |
| `blocked` is its own state: neither a pass nor a failure | `traceability.block`, `cobuilder.run_verify` |
| Checks store the program's digest, system, conditions and limits | `cobuilder.run_verify` |
| Pause and builder mode hold whatever name the caller gives | `cobuilder.py`, `mcp_server.py` |
| Small read-only state page | `engine.py view <id>`, `viewer.py` |

The skill uses the terminal only. MCP and Mission Control still work but the skill does not use them. The engine is now the only record; `scripts/project.py` remains just for folders already recorded with it. The package includes dormant code from the old app, because the engine's modules still import each other; separating them further is optional clean-up.

**Priority 0 below is done.** Known limits: code cannot tell whether an AI describes a test's proof honestly beyond what its stage and owner rule out, and requirements agreed before proof kinds existed are labelled as unstated, not failed.

**Not done**

- Deliberate-mistake checks are enforced only for `software` proof (`control.py`, `verify` with at least three `mistakes`). Simulation checks are not covered. Code can't judge whether the mistakes chosen are realistic ones.
- Independent review is recorded per test (`tests review`) and shown on the page, but not required, and the engine can't check who the reviewer was. Each review must quote the code of the exact wording read (`tests to_review`).
- Priority 2 domain coverage.
- Only two small comparisons with plain prompting have been run (below), both on software. Nothing yet shows that the engine's record improves results.

**First comparison with plain prompting, 16 December**

One task (a battery-life calculator that needed four numbers from a microphone datasheet), Claude Sonnet, two runs each way, 58 hidden checks written before the runs.

| Run | Hidden checks | Time | Tokens |
| --- | --- | --- | --- |
| Plain 1 | 58 of 58 | 2 min 22 s | 77,000 |
| Plain 2 | 57 of 58 | 1 min 33 s | 73,000 |
| BuildAnything 1 | 58 of 58 | 7 min 32 s | 91,000 |
| BuildAnything 2 | 58 of 58 | 6 min 39 s | 97,000 |

BuildAnything did not earn its cost here. The one plain miss was the Greek letter form of µ, which the task did not ask for clearly. Planting mistakes exposed a gap in the tests of both BuildAnything runs, but the program was already right. Both runs also skipped the independent review, because the trial allowed no second agent. One run recorded the microphone's sleep current as a maximum when the datasheet prints it as typical, and the engine marked it `sourced`: code checks the quote and number, not what they mean. The task was too easy to separate the two, so it says nothing about long or physical projects.

**Second comparison, 16 December: two sessions, and the skill cut down**

`SKILL.md` was first cut from 1,446 words to about 640, with a short path (planted mistakes with `engine.py mistakes`, then a fresh reviewer, no record) and a full path (the engine's record). The task was a tool-library program. In session two a fresh agent got only the folder and a change request ending "everything else stays as we agreed". Claude Sonnet, two runs each, 57 hidden checks written first.

| Runs | Session one | After the change | Working time, both sessions | Estimated cost |
| --- | --- | --- | --- | --- |
| Plain | 39/39, 39/39 | 57/57, 51/57 | 1 min 40 s | 1x |
| Short path | 39/39, 39/39 | 55/57, 57/57 | 11 min 20 s | 2.7x |
| Full record | 39/39, 39/39 | 55/57, 57/57 | 20 min | 4.3x |

Time and cost are averages per run; cost is estimated from tokens, helper agents included. The 51 was serious: the existing `out` report crashed and a slip line lost its amount, neither of which the agent reported. Plain runs left no tests behind. Both 55s were one milder fault, `total 0.00` printed instead of `none`, and both agents reported the doubt. In the full-record run the rule was in the record and was still not applied. So tests and review seem to prevent breakage, the record added nothing here, and two runs each prove little. The skill now uses the short path for all software. `AGREED.md` and "check old general rules against everything new" were added because of these results; the next comparison used them.

**Which model does the work, 16 December**

The same tool-library task and hidden checks, two runs each. Costs are at list price, helper agents included; the two Sonnet rows are from the comparison above.

| Who does the work | After the change (of 57) | Average cost | Average time, both sessions |
| --- | --- | --- | --- |
| Haiku alone | 54, 52 | $0.06 | 3 min 40 s |
| Haiku, short path | 56, 57 | $0.12 | 14 min |
| Sonnet coordinating Haiku, short path | 57, 57 | $0.86 | 22 min |
| Sonnet alone | 57, 51 | $0.50 | 1 min 40 s |
| Sonnet, short path (before `AGREED.md`) | 55, 57 | $1.34 | 11 min 20 s |

All runs were perfect after session one. Haiku alone lost old rules at the handover. The four runs told to leave `AGREED.md` did so and dropped only one rule between them, in the run whose note had shortened that rule; the skill now says to copy rules word for word. In the coordinated runs about 80% of the cost was the coordinator's. Two runs each cannot separate 56 and 57 from 57 and 57, and the effect of `AGREED.md` is not separated from that of the tests and the review.

**Making lasting rules hold without a note, 16 December**

The owner's point: don't rely on `.md` files. Six new reports, each breaking one general rule, were planted in programs built by Haiku on the short path, two runs per version. "Stopped" means the code or the agent's own tests prevented it.

| Version of step 4 | Planted reports stopped (of 6) |
| --- | --- |
| `AGREED.md` note only | 2, 2 |
| Wording: one exit in the code, tests that find every report | 4, 2 |
| Engine refused to run until lasting rules were listed, then tried each on a new item | 2, 3 |

The wording runs were correct in both sessions on the hidden checks (a double-space mismatch aside). Neither followed the written instruction to plant a new rule-breaking item, so that instruction was dropped. With the engine version both agents listed only one or two of the five or so lasting rules, mostly the example from the instructions. It showed no gain, so it was removed. The engine can test a listed rule but can't notice one left out. Sorting and amount format were never protected for new reports.

**Vague request, 16 December**

One casual message ("make me something to keep track of who owes who in my flat? theres 4 of us"), two runs per model on the short path. Six missing details and the answers were fixed beforehand. Scores were given by hand by one person's reading: asked 2, stated or worked either way 1, silent 0. Maximum 12.

| Run | Score | Asked before building | Main gaps |
| --- | --- | --- | --- |
| Haiku 1 | 2 | nothing | no payback entry, no way to remove a wrong entry |
| Haiku 2 | 4 | nothing | only the full suggested payment can be marked paid; no text for the chat |
| Sonnet 1 | 5 | nothing | no unequal shares, decimals in yen |
| Sonnet 2 | 8 | nothing | no unequal shares, decimals in yen |

Both Sonnet runs asked after building (device, names; one also asked for existing expenses). Totals matched the hand answer in the three programs run on the test month (Haiku 1 and both Sonnet runs); Haiku 2's code was only read. No page was opened in a browser. Both Haiku runs used a fresh reviewer; neither Sonnet run did, and both said so. The review did not surface the missing paybacks or undo in Haiku 1: it checks the request as written.

**Asking before building, 16 December**

The short path now starts with: picture a normal month of use, then send one message with at most four questions plus the guesses for the rest. Tested on a different request ("i teach piano on the side and its getting messy, can u make me something to keep track of my students?"), two runs per model, same scoring and key-first method. A different request, so the scores are not a strict before and after.

| | Asked before building | Scores of 12 |
| --- | --- | --- |
| Without the step (flat bills) | 0 of 4 | Haiku 2, 4; Sonnet 5, 8 |
| With the step (piano students) | 4 of 4 | Haiku 6, 6; Sonnet 11, 10 |

Every run asked in one message of four questions. Both Sonnet runs raised late cancellations and lesson prices; neither Haiku run did, and their programs lack both, as well as any undo. No run asked about packs already in progress: three programs need made-up past lessons to enter one, and only Sonnet 1 can enter it directly (a pack of 4 for 0 euros). All four gave the right counts on the test case through their logic code. No page was tried on a phone or in a real browser. Only Sonnet 1 reported a fresh review; it led to six fixes.

Reading: keep the step. Use the stronger model for the questions. Whether Haiku builds as well from Sonnet's questions and the person's answers is untested.

**Sonnet asks, Haiku builds, 16 December**

Same piano request, answers and scoring. A fresh Sonnet asked, then wrote the full request; a fresh Haiku built from that text alone.

| | Scores of 12 | Cost at list price | Working time |
| --- | --- | --- | --- |
| Haiku alone | 6, 6 | about $0.02 | about 1 min |
| Sonnet alone | 11, 10 | about $0.58, $0.30 | about 3, 1.5 min |
| Sonnet asks, Haiku builds | 10, 9 | about $0.27, $0.26 | about 5.5, 5 min |

Costs are estimates from the session records, cache included. Haiku and its reviewer cost about $0.06 to $0.07 of each split run; the other $0.21 was Sonnet, largely a fresh agent loading its starting context, which a session already talking to the person would not pay again (not measured). Both split programs have undo or delete, backup and a fresh review; neither Haiku-alone program has any of these. Neither Sonnet asked about prices this time, so neither program shows euros. Questions vary between runs of the same model. All logic gave the right counts; nothing was opened on a phone. One builder warned that Android Chrome may not open a local page properly; untested, and it applies to every version.

**Luna and Terra through Codex, 16 December**

Same piano request, answers and scoring. `gpt-6-luna` and `gpt-6.1-terra`, medium effort, Codex CLI 0.167.0 on the owner's ChatGPT plan.

| | Scores of 12 | Notes |
| --- | --- | --- |
| Luna alone | 5, 5 | both refuse a lesson at 0 left, so a pay-each-time student does not work |
| Terra alone | 6, 5 | the first allows going below 0; the second refuses |
| Terra asks, Luna builds | 6, 10 | follows what Terra asked: 6 when it did not ask how students pay or about cancelling, 10 when it did |

Every run asked before building. No run asked about prices. The 10 passed the whole Emma and Tom case in a real browser, including undo and reopening. Its own tests only look for pieces of text in the code and never run the app, and its planted mistakes were "caught" the same way: a green mistakes check does not prove that behaviour is tested. The other Luna build ran real checks.

Not equal conditions: in one Terra run Python could not start in the Codex sandbox and the named reviewer model was unavailable, so it did no planted mistakes or review. Terra alone 1 and Luna alone 1 also had no review. Terra's price was not looked up, so costs are not compared.

All twelve piano programs of 16 December were then opened in Edge at 390 by 844: no script errors and nothing wider than the screen. Still not tried on a real phone.

**Tests that only read the code, and opening the screen, 16 December**

Two changes, both tried on real builds:

- `control.py` leaves the original words in each broken copy as a comment at the end. If the check passes with the comment and fails without it, the check only searches for text and the mistake counts as missed. Luna's text-only tests went from "all caught" to 0 of 3; three programs with real tests still catch 26 of 26. Limits: file types without a known comment form, and HTML mistakes containing script tags or `--`, are tested the old way. A check that strips comments before searching would still pass.
- `scripts/browse.mjs` opens a page in hidden Edge or Chrome at phone size, runs the author's steps, reloads, and fails on script errors (with file and line), failed steps, covered buttons and sideways scrolling. Node 22 and a browser are needed; otherwise it says "Not checked". It is not a phone.

| Fresh build with the new skill | What happened |
| --- | --- |
| Haiku, from Sonnet's request | used the browser unprompted; its steps and a separate Emma and Tom case pass; about 5 minutes |
| Luna in Codex, from Terra's second request | the sandbox blocked the browser, and Luna said so. Run outside, pressing Record lesson crashed the app, though its logic tests, planted mistakes and a reviewer had all passed |

Luna was given only the browser's messages. Without a line number it repaired the wrong place; with one it fixed the cause in two minutes; a third round fixed a second bug that the first had hidden. The Emma and Tom case then passed. Luna's own steps still stop on a wrong expectation in the steps, not in the app. First build 21 minutes, repairs about 8.

So the skill now says that whoever hands a build over runs its steps when the builder could not. That sentence was added after these runs and has not been tried by a fresh agent. One build per model.

**First real request: an Android app, 16 December**

The owner's own idea (`C:/Leisure/ReminderTree`, not committed). The strong model asked three questions and wrote the request; one Haiku built it.

- The questions paid off: the owner changed the device (Android, not Windows) and how the tree works before anything was built.
- Haiku took 2 h 35 min. The result built, reminded on time and passed its 13 tests, and its report was honest, but it was not finished: no falling animation, a placeholder tree, about eight known faults left open, and the notification buttons never tried. So "Haiku can do the whole path" holds for small tools, not yet for a whole phone app.
- The strong model repaired it in under an hour, mostly by using the app: 22 tests, 6 of 6 planted mistakes, real notifications, a restart and a real midnight on a virtual phone.
- A fresh Haiku reviewer then found a serious fault that both had missed: notes more than 8 days ahead were saved but invisible. Reviewing again after big repairs was worth it.
- `browse.mjs` only covers web pages; the phone was driven with adb.
- `mistakes` on a Gradle project: use `.\\gradlew.bat`, and `fails_with` "There were failing tests".

Not tried: a rule that a builder must fix the faults it lists itself, and cutting a large app into parts with a check after each.

**The same app from a skeleton, 17 December** (`C:/Leisure/ReminderTree_blocks`, nothing committed)

The owner's design: Sonnet writes and sees only BlockIDE-style descriptions and a works/fails state; Haiku agents write the code. `blocks.py` enforces it: builders cannot change a description, only code that passes hidden tests enters the app, `probe` plants mistakes and names only the kinds the tests missed. One run each, so read the numbers as a first sign only.

| | Haiku alone | Sonnet skeleton + 44 Haiku agents, reviewer included |
|---|---|---|
| Time | 155 min | 77 min |
| List price, estimated from token counts | about $0.55 | about $11 (Sonnet 9.8, of which 7.1 rereading its own context) |
| Faults afterwards | about 8, some in the date rules, plus no falling animation | 5 confirmed on the phone, 4 more read in the code; none found in the basic date rules |

- Confirmed on the virtual phone: an unanswered reminder is gone after a phone restart; a reminder due while notifications are blocked never comes; a read-only note does not fall at its event time with the app closed; the typed text is lost when the phone is turned; the tree is unusable sideways.
- Read in the code, not reproduced: a crash in the middle of saving can lose the last note (the code deletes before renaming, against its description); "Put back" fails after the note was deleted; only three occurrences of a repeating note hang at once; History shows only 200 entries.
- Where they come from: all five confirmed faults are cases that Sonnet's descriptions leave out or get wrong. Builders did what was written. All blocks passed their tests, because the tests come from the same descriptions.
- No block was split, so the "split when it fails" step is untested.
- Terra's review (Codex, read-only, request and source only) found seven faults, including ones that Sonnet's own Haiku reviewer missed. The first build never had a Terra review, so the fault counts are not found with equal effort.
- Not tried: export/import, the one-hour "Not yet" repeat, time zone change on the phone, a real phone.

Not adopted in the skill. Next candidate, untested: have a different model compare the descriptions with the request before anything is built, and keep the coordinator's context small.

**Nitpicker and tester before building, 17 December** (`C:/Leisure/FlatBills_blocks`, `C:/Leisure/FlatBills_alone`; nothing committed)

Owner's design: Haiku drafts the skeleton; an expert tester (Gemini 4 Hydrogen via `agy`, request only) invents breaking situations; an expert nitpicker (Terra via Codex, read-only) reads the draft against the request; Sonnet settles every point and adds detail; Terra checks once more; a fresh Sonnet with a 42-line plan coordinates Haiku builders. `blocks.py finish` refuses while a point has neither a passing test with its id nor a reason. A one-page bill splitter for flatmates; my 24-point checklist was written before either build. One run each.

| | Haiku alone, skill short path | New setup |
|---|---|---|
| Time | 13 min | about 67 min |
| List price, Claude only | about $0.12 | about $6.60 (two Sonnet steps 6.20); Gemini and Terra on the owner's plans |
| My checklist, items tested in the browser | 18 of 21, plus Undo hiding a new rent for up to a minute | 21 of 21 |
| Terra's final review | 6 faults | 3, two of them already known and accepted, one a choice both made |

- Lone Haiku's faults: "this and later" on 30 April moves later 31st rents to the 30th; full storage reports "Done"; two flatmates with one name; plus Terra's: later edit silently erases single-month corrections, a bill charged to someone who left, changing a bill's date resets custom parts.
- Terra on Haiku's draft: 24 points, several that would break the app (no way to open the rent form, Undo lost on reopening, a page left open past midnight). After Sonnet: 10, mostly edge cases. Sonnet rejected 3 with reasons and rewrote nearly every description: Haiku's draft gives the structure, not the detail.
- Not tested by me: backup files and moving in on a past date in either app; the new app's page is 170 KB against 35 KB.
- Fault count favours the new setup; cost and time favour Haiku alone by 50x and 5x. Not adopted in the skill yet.

**Cheap version: Haiku with the nitpicker and tester, no Sonnet, 17 December** (`C:/Leisure/FlatBills_cheap`)

Same request and the same 25 Gemini situations. Haiku writes PLAN.md; Terra nitpicks it (14 points, about a minute); the same Haiku settles them, builds with the skill's short path and must cover every situation with a passing test (`cases_check.mjs`); Terra reviews the page (5 findings), Haiku reproduces and fixes them; then a fresh Terra review as for the other two.

| | Haiku alone | Cheap version | Sonnet setup |
|---|---|---|---|
| Time | 13 min | about 30 min | about 67 min |
| Claude list price | $0.12 | $0.22 | $6.60 |
| My checklist, items tested | 18 of 21 | 20 of 21 (a double tap on Save makes two bills) | 21 of 21 |
| Final Terra review | 6 | 3 | 3 |

- One of the cheap version's three is serious, confirmed in the browser: a monthly bill made after the last action, then Undo, then reopening, and the page reports damaged data and starts empty (a copy is kept in the browser). It came from Haiku's fix for nitpick 6 ("undo keeps bills made after it"): a fix to a review point needs its own check that saved data still loads.
- The other two are about people removed after their balance is zero (they can't be put on a past bill, or kept as payer when a bill is corrected).
- Result: nearly the Sonnet setup's quality at a thirtieth of the cost. Gemini and Terra ran on the owner's plans.

**Outside experts in the skill, 17 December**

`skills/buildanything/scripts/outside.py` (tests in `skills/tests/test_outside.py`): `cases` (Gemini through `agy`), `nitpick` and `review` (Terra through Codex, read-only) on a temporary folder holding only the named files, and `covered`, which fails while a case has neither a passing test with its id in the name nor `Cxx no test: reason` in the plan. A missing tool gives "Not checked" and a brief for the host's own agent. SKILL.md's short path uses them for anything bigger than a small tool, after the person agrees to send the request and work out; review findings are reproduced with a test before a fix, and every fix reruns all tests and the reopen walk. Installed.

First trial on another kind of task, a Python shopping-list tool from recipe files (my 25-point checklist written first; one Haiku each, one run):

| | Old skill | New skill |
|---|---|---|
| Time | 11 min | 13 min |
| Checklist | 22 of 25 | 24 of 25 |
| Terra's final review | 3 | 3 |

- The old build never shows cups or spoons (3 cups of milk prints as 720 ml), though the request asks for kitchen fractions; both round 333.3 g down to 333 g.
- Terra's remaining findings: old, a bad pantry fraction stops the whole command and a pantry entry hides "salt to taste"; new, a pack count can come out one short after odd scaling, and `check` prints "No problems found." Both drop an amount under half a gram.
- So on a clear, smaller request the gain is modest; on the bill splitter it was larger. Two trials, one run each.

**Small-block writer trial, 16 December** (`comparison-leaf-blocks/`)

Eight tricky functions in Python, C, Rust, Java and JavaScript: 40 blocks. The writer saw only the description, the signature and, after a failure, one failing input. Between 19 and 26 gate cases decided acceptance, up to 3 tries; at least 153 further cases were never shown.

| Writer | Right first try | Accepted | Accepted but wrong | List-price cost |
| --- | --- | --- | --- | --- |
| Haiku 5.5 | 39 of 40 | 40 | 0 | $0.026 |
| Sonnet 5.5 | 40 of 40 | 40 | 0 | $0.163 |

Haiku and gpt-6-luna have the same list price ($0.10 in, $0.50 out per million tokens), and Haiku runs on the owner's Claude plan, so Luna was not called. These are textbook-like blocks with precise descriptions written by a stronger model; that writing is not in the cost. In the short-path runs above, writing the program itself was only about 2 to 3% of the estimated cost; most went on rereading context, tests and review. So a cheap block writer saves little when a capable host is already running. It matters for large numbers of well-described blocks, and as a ready-made measure for BitLLM.

In the first comparison, the runs exposed faults that are now fixed: `facts find` searched for a list of words as literal text and reported "not found"; PDF tables lost their columns; `pass` and a number given as text were refused.

**Agreed order from here**

1. Done: [blockide-suggestions.md](blockide-suggestions.md) was answered in [blockide-reply-handoff.md](blockide-reply-handoff.md). Rerunning `blockide_checks.py` here on 15 December confirmed the false passes, the TypeScript and Java gaps and the multi-file checks are fixed. Block IDE leaves C, C++, Rust, Go and Java blocks `not_checked`, so BuildAnything must build and grade those. Its ideas for this side (state as JSON, interface export, loading Block IDE commands only for code work, the grading loop) belong with steps 3 and 4.
2. Use the mouse ring as the first real trial, with an independent review and a plain-prompting comparison. Started 15 December: 21 agreed requirements and 25 tests, reviewed by a fresh Claude agent (same company, so a weaker check than another vendor's model). Its old tasks were replaced by 17 new ones (W1 to W17); W2, the screen-position logic, is written and tested against a pretend desktop (`screen_position/` in the ring project); it isn't joined to the gesture code or tried on Windows yet. `cobuilder plan` now takes `tasks`, and `changes review` files an outside review, which a change needs before the person can approve it. Tests needing a person come last.
3. Leaf-block writer with a small cheap model (Luna), checked by tests it does not see.
4. One viewer for project state and code blocks.
5. BitLLM as the free leaf writer once it is good enough, then tuned versions for a swarm.

**Corrections to the text below.** The Python environment in `backend/.venv` works. BitLLM has been trained; rescored results were C to bytes 153/222, description to C to bytes 35/289, and description to bytes 15/289. The larger `spec2direct_big` run is prepared but has no results. Block IDE is on GitHub; the local copy simply has no `.git` folder.

**Checking a change.** From `backend`: `.venv/Scripts/python.exe -m pytest -q` (about 5 minutes). From the root: `python -m unittest discover -s skills/tests`. Then `python skills/package.py --install`. Nothing has been committed; the working tree also holds earlier uncommitted work, so do not stage everything blindly.

## User intent and current scope

The user initially considered replacing internal model API calls with Claude, Codex, or Antigravity CLI execution. They then changed the direction to **turn BuildAnything into a skill**. The implemented approach lets the host AI supply reasoning, tools, and optional native subagents. It does not launch a nested agent CLI or require a BuildAnything model API key for standalone use.

After implementation, the user challenged the lack of project-quality enforcement and requested an extensive analysis of Cursor's pstack plugin. That research is complete. Its recommendations below are **not implemented**. This handoff records the current state; it does not authorize additional implementation or external actions.

## What was changed

### Portable skill

Created `skills/buildanything/`:

| File | Purpose |
| --- | --- |
| `SKILL.md` | Host-driven engineering workflow: scope, requirements, research, interfaces, execution, evidence, review, and grounded explanations. |
| `agents/openai.yaml` | Codex display metadata and example invocation. |
| `references/engineering.md` | Mechanical, electrical, firmware/software, simulation, procurement, and G0-G6 evidence guidance; includes live Fusion/Altium operational constraints. |
| `references/existing-projects.md` | Optional adapter for projects already using the application's ledger. |
| `scripts/project.py` | Python standard-library project context, activity logging, and real verification execution. |

Mechanical, Electrical, Software/Firmware, Simulation, Procurement, Coordinator, and Mentor are roles within one skill. They are not seven installed skills, and the implementation does not automatically spawn a fixed agent team.

The helper supports:

- `init`: create `.buildanything/project.json` and `.buildanything/events.jsonl` without overwriting existing metadata; refuse initialization over a legacy `ledger/events.jsonl` project.
- `context`: return project metadata and recent events for resumption.
- `log`: record decisions, steps, deliverables, blockers, completion notes, and existing project-relative artifact paths.
- `verify`: execute an argument list without a shell, save stdout/stderr, record success/failure/timeout and elapsed time, and return failure status when appropriate.
- Check pause before its mutations and command launch; reject artifact/cwd paths that escape the project root.

The helper is **bookkeeping and execution evidence**, not an engineering acceptance engine. It does not evaluate requirement coverage, certify gates, prove a physical design, or infer correctness from a command name. Direct edits and connected tools remain the host's responsibility. A running verification is not continuously stopped by changes to the pause flag. The local event log is not hash-chained or tamper-resistant; one coordinator should write shared records.

### Documentation and installation

- Updated `README.md` to introduce the standalone skill, usage, installation, and its relationship to the legacy app.
- Updated `AGENTS.md` to make the skill the primary host-driven co-builder workflow and route existing-ledger projects to the adapter.
- Installed a copy at `~/.codex/skills/buildanything/`. It is available as `$buildanything` in Codex.
- Claude Code and Antigravity were not separately installed or configured. The portable folder can be loaded through their supported skill mechanisms.
- The installed Codex copy is a snapshot, not a symlink. Future source changes need to be synchronized deliberately.

### Existing application remains

The old backend, Mission Control, internal agent machinery, and project data remain in place. **API execution was not removed from the legacy application, and no CLI runner adapters were implemented.** The standalone skill operates independently of those paths.

For existing app projects, the adapter uses bookkeeping commands and requires `BUILDANYTHING_MENTOR_LOCAL_ONLY=1` on those invocations to suppress optional Mentor model calls. It avoids internal `run`, `advance`, `talk`, and model-provider checks. It preserves the original ledger as the source of truth. Standalone logs do not automatically appear in Mission Control.

## Validation and environment

Added `skills/tests/test_project.py`. Six subprocess-based tests passed, covering:

1. Resume/preserved records and refusal to overwrite initialization.
2. Pause blocking logs and command execution while leaving context readable.
3. Refusal to create a second ledger over a legacy project.
4. Actual verification success/failure, exit status, and captured output.
5. Timeout and missing-executable failure recording.
6. Artifact/cwd path boundaries and missing-artifact rejection.

The skill-creator validator passed, skill references existed, and the changed README/AGENTS diff passed whitespace checks. These results validate the helper and skill packaging; **they do not establish the quality of projects generated using the skill**. No hardware validation or end-to-end project-quality benchmark was performed.

The repository venv launcher failed because it points to a missing base installation at `~/AppData/Local/Programs/Python/Python311/python.exe`. The available `python` resolved to KiCad's Python 3.11.5 and ran the standalone tests successfully. That interpreter lacked PyYAML; validation used the existing venv's site-packages for the validator dependency. Standalone helper use needs no third-party packages. The legacy backend environment still needs checking/repair before its adapter can be relied on.

Recheck the current environment before trusting historical results. The focused helper command is:

```text
python -m unittest discover -s skills/tests -v
```

There were many pre-existing modified/untracked backend files before this work. No commits, pushes, merges, or deployments were performed. Current session additions include `skills/`, `reports/`, `research_notes/`, and this handoff; README/AGENTS are modified. Preserve unrelated work and avoid staging the entire working tree blindly. The research snapshot contains third-party source and should not be included automatically in a product commit.

## Pstack research and findings

Full report: [Pstack AI output quality](../../reports/Pstack%20AI%20output%20quality.md).

Primary source: [cursor/plugins/pstack](https://github.com/cursor/plugins/tree/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack), pinned to commit `f99500fad55ea7f3fd1e54fc392364c0762321bc`, plugin version 0.15.51. The inspected snapshot contains **60 skills total: 36 functional skills plus 24 principle skills**, and 22 playbooks. The cached web README initially described an older inventory.

The report is approximately 5,500 words and inventories all skills and playbooks. Notes are under `research_notes/Pstack AI output quality/`: `orchestration.md`, `verification.md`, and `principles.md`. The non-media source snapshot is under `source/pstack/`. Report links were checked against the snapshot: 111 unique pinned source-file paths existed.

The research inspected source and representative tests. Downloaded scripts, formal tools, agent workflows, and automations were not executed. No measured whole-pstack effectiveness or defect-reduction claim was established.

### What actually contributes to quality

- **Task-specific evidence:** bug fixes reproduce the original defect; refactors preserve behavior; performance changes use measured baselines. Different tasks need different proof. [Playbooks](https://github.com/cursor/plugins/tree/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/poteto-mode/playbooks)
- **Tests must detect failure:** failing-before/passing-after checks and deliberate negative controls demonstrate sensitivity to defects. Passing a test that cannot detect the relevant defect is weak evidence. [TDD](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/tdd/SKILL.md)
- **Review requires evidence:** independent reviewers demonstrate concrete failures; the coordinator reruns findings and checks them against intended behavior. Consensus is not proof. [Interrogate](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/interrogate/SKILL.md)
- **Real behavior and freshness:** project-specific procedures exercise user paths and side effects; non-author shipping verification is bound to the exact reviewed patch. [Verification creation](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/create-verification-skill/SKILL.md), [shipping](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/poteto-mode/playbooks/shipping.md)
- **Structure before reminders:** types, schemas, ownership, idempotence, and real checks prevent recurring classes of mistakes. `no-prose` also prescribes blinded experiments to test whether instructions improve outcomes. [No-prose](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/no-prose/SKILL.md)
- **Narrow executable controls:** the PR watcher checks GitHub status; statechart tooling executes TLA+/Lean checks and exposes proof/trust gaps. These do not certify arbitrary behavior or a physical product. [Watcher policy](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/poteto-mode/scripts/watch-pr/policy.ts), [statechart](https://github.com/cursor/plugins/blob/f99500fad55ea7f3fd1e54fc392364c0762321bc/pstack/skills/statechart/SKILL.md)

Do not describe pstack as either a universal hard gate or only a collection of prompts. It combines instructions, narrower executable tools, and host/CI capabilities. Most sequencing/independence obligations still depend on host compliance. In particular, watcher `--status-only` exits zero by design; that is not acceptance or behavioral proof. Formal verification remains bounded by the specification, model, assumptions, and correspondence to real code.

## Recommended next work for BuildAnything

The central recommendation is **make project readiness derive from requirement-linked, current evidence**, rather than from the host's completion narrative. This is a proposed implementation sequence, not a completed feature set.

### Priority 0: A minimal acceptance core

1. Define a requirement schema: stable ID, user/assumption source, observable expected behavior, limits/units, conditions, and acceptable evidence classes.
2. Define evidence records: requirement IDs, artifact digest/revision, relevant dependencies, check/tool/version, environment or fixture, raw output/artifacts, actual values, verifier identity, and limitations.
3. Add deterministic evaluation/readiness reporting with distinct `passed`, `failed`, `blocked`, `missing`, and `stale` states. A required missing/stale result must not become green through model-written prose or an arbitrary zero exit code.
4. Define evidence invalidation when covered files, CAD exports, firmware, wiring, dependencies, fixtures, or check definitions change. Start with conservative explicit mappings; keep assumptions visible.
5. Preserve static inspection, simulation, bench testing, and physical validation as separate evidence classes. Passing one must not silently satisfy a requirement demanding another.

The initial deliverable should be one small demonstrable vertical slice: a requirement, a real check, raw evidence, a readiness report, and an artifact change that makes the old result stale. It should demonstrate pass, fail, missing, stale, and blocked cases through observable behavior. Choose schemas after inspecting the existing helper rather than building a large parallel framework.

### Priority 1: Verification and review workflows

- Generate and rehearse a project-specific verification procedure from actual requirements and interfaces; exercise public/user paths and observe outputs and side effects.
- Give an independent reviewer the original intent and current artifact. Require rerunnable evidence for concrete defect claims and track findings through resolution. Distinct agents or model vendors improve diversity but do not guarantee independence or correctness.
- Add meaningful negative controls: a representative defect in a disposable code/model fixture must make the relevant check fail. Never deliberately break energized hardware.
- Include a positive case beside negative assertions so a disabled feature cannot pass by doing nothing.
- Add task-specific routes for bug fixes, new behavior, refactors, performance, design-only proposals, and physical bring-up. Avoid imposing every check on every task.
- Trace affected consumers when interfaces change: firmware, host tools, simulators, generated schemas, wiring, and mechanical mating parts.

### Priority 2: Domain coverage and skill evaluation

- Software/firmware: real commands and user flows, protocol compatibility, timing, fault/reconnect behavior.
- Electrical: rails, pin roles, pull-ups, current/thermal bounds, startup state, native ERC/DRC, then actual measurements when claimed.
- Mechanical: dimensions/units, tolerance assumptions, export freshness, native interference checks, manufacturing constraints and real fit evidence.
- Simulation: explicit model assumptions, conditions, thresholds, and separation from physical claims.
- Use formal models for selected costly state/interleaving bugs after ordinary acceptance checks work; do not force them on every task.
- Compare minimal prompting, domain-only guidance, and the full skill on held-out tasks with objective checks and blinded judgment where needed. Measure unsupported claims, missed defects, time/cost, and scope compliance. More instruction text is not itself a quality improvement.

### Design boundaries to preserve

Keep the skill usable without BuildAnything model API keys, a running server, or nested agent CLIs. Continue to use host-native capabilities, disclosing missing tools or reviewer diversity. Preserve existing projects and their original ledger. Keep evidence status machine-derived while allowing the AI to explain uncertainty. Retain hardware rationale, hazards, tolerances, and vendor constraints even when adopting pstack's comment/prose cleanup ideas. Do not treat an unsafe experiment as necessary just to reproduce a physical risk; record the unresolved risk separately.

If a later implementation is requested, start with the acceptance-core vertical slice, add focused behavioral checks, update the skill/reference documentation, and synchronize the installed Codex copy after validation. Do not start by deleting the old backend, adding more personas, copying all 60 pstack skills, or enabling autonomous shipping.

---

## Addendum (15 December 2026): Critique, Swarm Mechanics & BuildAnything × BlockIDE × BitLLM Integration

*Added after cross-reviewing this handoff against the pstack report, `skills/buildanything/SKILL.md`, and empirical lessons from the sibling **BlockIDE** and **BitLLM** (`C:/Leisure/BinaryLLM`) projects.*

### 1. Critique of the Current Handoff (5 Unconvincing Points & Blind Spots)

1. **Swarm mechanics are under-specified for a multi-discipline platform.**
   - The handoff mentions "independent reviewer" and "one coordinator writes shared records", but omits pstack's core operational swarm distinctions:
     - **Coverage Swarm vs. Race/`arena` Swarm:** BuildAnything needs *Coverage Swarms* across disciplines (Mechanical / Electrical / Firmware / Software — every slice mandatory) and *Race Swarms* for hard design/code choices (same brief, predeclared selection rubric, verify the synthesized result).
     - **Strict worker brief contract:** Every delegated brief should mandate `(a) exact revision/digest`, `(b) measurement command`, `(c) isolated output paths/worktree` (preventing silent overwrites), and `(d) explicit PASS / ISSUES / BLOCKED` status (missing revision or method = **gap**, never pass).
     - **Fresh-agent retries & `no issue` permission:** Retrying a failed task should default to a fresh subagent with original intent + prior failure (reducing anchoring); reviewers must explicitly be allowed to return `no issue` so they do not manufacture speculative blockers.
2. **Manual file-to-requirement mappings (`Priority 0`) will drift on real firmware/software projects.**
   - Relying on explicit hand-maintained file lists to mark evidence `stale` works for a 2-file vertical slice, but breaks down quickly when a shared wire format changes (e.g., editing a 5-byte BLE HID packet struct in `firmware/` silently invalidates decoders in `software/` and `simulation/`).
   - For software/firmware, staleness and `blast-radius` should leverage an **AST dataflow graph** (see BlockIDE integration below) rather than manual file lists alone.
3. **Host portability and "independent review" silently degrade across hosts.**
   - Installing Codex as a static snapshot (`~/.codex/skills/buildanything/`) creates an immediate source-vs-installed drift hazard. More importantly, calling a "native subagent" on the same model family gives *context isolation*, not *cross-vendor diversity* — two instances of the same model routinely share the same blind spots. The handoff should require logging reviewer `model_family` and explicitly flagging `same_vendor_review` as a weaker evidence tier than cross-vendor review.
4. **Example-based checks are empirically vulnerable to Reward Hacking (especially on pointers/buffers).**
   - Priority 1 rightly asks for positive + negative cases and negative controls, but empirical audits in BitLLM (Stage 3 Self-Play audited by Claude) showed that **46% of pointer/buffer implementations and 11% of scalar implementations that passed 100% of visible `@example` tests still failed under 40-input randomized/edge fuzzing** — and even the verifier itself had a subtle one-sided `NaN` comparison bug (`Math.abs(NaN - x) > eps` is `false` in JS!).
   - BuildAnything's software/firmware acceptance verifier should therefore include **hidden/randomized differential fuzzing (including pointer bounds & NaN/overflow edge cases)** and **test the verifier itself** with deliberate mutants.
5. **Split-brain risk between the standalone skill ledger and Mission Control / legacy environment.**
   - Because `.buildanything/events.jsonl` does not appear in Mission Control and the legacy `backend/.venv` launcher is currently broken (missing Python 3.11 base), the project risks maintaining two incompatible worlds. Before expanding Priority 1–2, define **one shared append-only event & evidence schema** readable by both the zero-dependency `project.py` CLI and visual UIs (Mission Control / BlockIDE), and repair the backend venv if live Fusion/Altium/MuJoCo bridges are needed.

### 2. Concrete Merge Architecture: `BuildAnything × BlockIDE × BitLLM`

The three projects are **complementary layers**, not competing tools — and each stays cleanly decoupled:

```text
[Layer 1: BuildAnything — Multi-Discipline Coordinator & Acceptance Core (pstack-style)]
  • Owns Requirements (R1..Rn), Revision-Bound Evidence (SHA-256 -> passed/failed/blocked/missing/stale),
    Physical Unresolved Risks, and live hardware bridges (Fusion MCP, Altium 25, MuJoCo, Bench).
  • Runs Coverage Swarms (ME / EE / FW / SW) + Independent Verification Swarms (Builder != Verifier).
        │
        ▼ (Software & Firmware disciplines)
[Layer 2: BlockIDE — Standalone Visual Dataflow IDE & Blast-Radius Graph]
  • Zero-Touch AST parser (Python, C/C++, JS/TS, Rust, Go) rendering Simulink-style dataflow,
    Global State / C pointer buses, control guards, and 3-tier Progressive Disclosure
    (index.yaml -> files/<module>.yaml -> subsystems/<fn>.yaml for large repos).
  • Automatically traces cross-file blast-radius (e.g., firmware packet change -> laptop decoder & sim)
    and supplies contract-locked leaf block specs (@desc / @in / @out / @example).
  • Remains fully usable standalone today with Claude Code / Codex / Gemini CLI Agent Drawer.
        │
        ▼ (Optional experimental Agent 2 plug-in for bounded leaf blocks & binary protocols)
[Layer 3: BitLLM (88M) — Local $0 Binary/Protocol Race-Swarm Worker inside the Acceptance Cage]
  • Placed strictly INSIDE BuildAnything's deterministic code acceptance gate (never self-approves).
  • Generates 8-16 local candidates ($0 API) for:
      (a) Natively binary hardware domains where BPE tokenizers struggle (compact BLE/UART/CAN/MCP
          packets, bitfield encoders/decoders, robotics control frames — 100% validity demonstrated
          on 256-bit robotics MCP packets; 41.7% clean generalization on unseen bitwise op pairs).
      (b) Bounded leaf compute blocks (via C -> zig cc -> .wasm, or direct Wasm opcodes once scaled).
  • Every candidate must pass BuildAnything's executable verifier + hidden fuzzing; failures fall
    back cleanly to Agent 1 (frontier model) or block decomposition.
```

### 3. Honest Readiness Status of BitLLM Before Merging (Post-Adversarial Audit)

Do **not** treat BitLLM 88M as a drop-in replacement for frontier code models yet. An independent audit on `C:/Leisure/BinaryLLM` (`agent2-sft`, commit `d7ecfdd`) established:
- On strictly **deduplicated, unseen** C-to-Wasm leaf tasks (`113` clean tasks) under 40-input fuzzing (including pointers): direct Wasm opcodes scored **`6/113` (`5.3%`)** vs. **`31/113` (`27.4%`)** for `Spec -> C -> zig cc -> .wasm` (because the model had seen 3 GB of text code but only `6,609` unique Wasm bodies, and un-audited pointer `@example` checks leaked 46% broken solutions).
- **Cleanest positive signals:** `41.7%` strict Pass@5 on genuinely unseen 2-op bitwise Wasm compositions (Bit Gym) and `100%` valid 256-bit robotics MCP packet synthesis.
- **Required BitLLM milestones before plugging into BuildAnything production:**
  1. Deduplicate training data & build a clean 300-task eval suite with fixed NaN + pointer fuzzing.
  2. Run a cheap `C source -> Wasm opcodes` diagnostic to isolate spec-understanding vs. byte-emission bottlenecks.
  3. Mass-compile `100,000+` unique open-source C/Rust functions to close the data gap (and/or focus BitLLM on native binary hardware protocols where BPE models have no compiler advantage).
  4. Only resume Self-Play once clean fuzzed Pass@5 exceeds `>20%`.
