# Working with the BuildAnything engine

The engine is the project's single record: requirements, tests, results, decisions and gate status. Use it on the skill's full path, and for any project that already has `ledger/events.jsonl`. Never start another record beside it, and if it can't start, report its message and fix that.

Run every command through the launcher, with any Python 3, from any folder:

```text
python <skill>/scripts/engine.py projects
```

The engine is packaged with the skill and runs on plain Python 3.11+. On a computer that has the BuildAnything source it was installed from, the launcher uses that live copy and its `projects` folder; elsewhere projects live in `~/BuildAnything/projects`. `--data-dir <folder>` before the command or `BUILDANYTHING_DATA` changes that, and `BUILDANYTHING_HOME` names a specific source folder. Exit code 3 means the engine could not start, with the reason. A command that needs a part left out of the package says so. Never invoke `run`, `advance`, `talk`, AI code generation, or model-provider checks; those call the application's own paid models.

```text
python <skill>/scripts/engine.py create --name "Desk lamp" --aim "Toggle a USB lamp with two claps" --gate-profile advisory --builder-mode external_ai
python <skill>/scripts/engine.py cobuilder <id> context
python <skill>/scripts/engine.py cobuilder <id> plan --params <json>
python <skill>/scripts/engine.py confirm <id> --ids <id,id>
python <skill>/scripts/engine.py cobuilder <id> summary
python <skill>/scripts/engine.py cobuilder <id> log --params <json>
python <skill>/scripts/engine.py cobuilder <id> verify --params <json>
python <skill>/scripts/engine.py cobuilder <id> deliverable --params <json>
python <skill>/scripts/engine.py tests <id> propose_result --params <json>
python <skill>/scripts/engine.py tests <id> summary
python <skill>/scripts/engine.py facts <id> find --params <json>
python <skill>/scripts/engine.py facts <id> add --params <json>
python <skill>/scripts/engine.py view [<id>]
```

Inspect `paused`, `canBuild`, `policy`, `directivesText`, `currentGate`, and `rootPath`. If paused or `canBuild` is false, do not mutate the project; report the controlling policy without rewriting it. Read-only context remains available. Respect department-specific directives by requesting `context --params {"department":"Electrical"}` when appropriate.

`--params` takes JSON, or `@path/to/params.json` to read it from a file. Prefer the file form on Windows.

`plan` files requirements and the tests that would prove them. Nothing is written if any entry is invalid. `person_said` holds the person's exact words; `added_because` holds the engineering reason for anything they did not ask for. `stage` is `design`, `before_buying`, or `built`; only a `design` test can be proven without the real device. Give `metric`, `unit`, `min`, `max` for a measured test. Once the requirements gate (G2) has passed, change requirements through `changes propose` instead.

```json
{"requirements":[{"key":"R1","text":"Two claps within 600 ms toggle the lamp","verification":"Feed timed claps to the detector","person_said":"toggle a USB lamp with two claps","proof_needed":"software"}],
 "tests":[{"covers":["R1"],"title":"Two claps toggle","owner":"Software","procedure":"Run software/check_claps.py","pass_if":"Two claps toggle and one clap does not","stage":"design","proof":"software"}]}
```

`plan` also takes `tasks`: `{"key":"W1","department":"Software","title":"Write the clap detector","depends_on":[]}`. Replace an outdated task with `retire <id> --ids <task ids> --reason "..."`, then file the new ones.

`proof_needed` and `proof` are one of `design`, `simulation`, `software`, `bench`, `device`. Bench and device proof satisfy anything weaker; simulation and software do not stand in for each other. `needsStrongerTest` in the reply lists requirements whose planned tests could never prove them: add a test that can. `device` proof needs stage `built`, and only a person can record what real hardware did.

A change must be reviewed before the person can approve it. Have someone other than the author review it, then file what they found with `changes <id> review --params {"change_id":"chg_...","code":"<code from changes list>","by":"fresh reviewer","model":"Claude Opus 5.5","same_vendor":true,"recommendation":"approve","summary":"..."}`. `recommendation` is `approve` or `caution`; caution needs `risks`. Never write a review nobody did. `changes approve` with `change_id` is the person's decision.

Confirming is the person's decision. Use `confirm` only for the ids they agreed to.

For a new project choose the profile `rapid` for software, `advisory` for a prototype, or `strict` when physical hardware needs staged evidence. Keep the person's existing profile otherwise.

Work goes round this loop: `cobuilder plan`, build, `cobuilder verify` with `files`, then `tests propose_result` citing its `eventId`. Under `rapid` and `advisory` a design-stage result records itself when the evidence holds; under `strict`, or for built hardware, it waits for the person. Only the coordinator writes the record; other agents return evidence to it. Choose `device` proof for any claim about how the built thing performs and `software` for a pure program, and don't lower a need to make it pass.

When the person asks to see the project, run `view <id>`. It opens a small read-only page, which later commands keep current. Don't open it unasked.

Example parameters:

```json
{"kind":"step","department":"Software","title":"Define gesture interface","summary":"Documented units and timing","files":["software/interface.md"]}
```

```json
{"title":"Host checks","cwd_rel":"software","files":["software"],"command":["C:/path/to/python.exe","-m","pytest","-q"],"timeout_s":120}
```

`files` lists the project-relative files or folders this check covers. Without it, the result is kept but cannot back a requirement's test. When the returned `canBackTests` is true, propose the result with `tests <id> propose_result --params <json>` using `test_key`, `outcome` or `value`, `evidence`, and `evidence_events` set to the returned `eventId`. If a covered file changes, run the check again; the engine refuses the old one.

A passing result for a `software` test is refused until a cited check has been shown to fail. Add three or more different, realistic errors to `verify`: `"mistakes":[{"file":"software/gestures.py","old":"gap <= 600","new":"gap <= 6000"}, ...]`. `old` must appear exactly once in a covered file. After the check passes, the engine runs it on a copy holding only the listed files, then on one broken copy per error; your own files are untouched. `control.missed` lists the errors that got through. Strengthen the check so it catches them, or pass `harmless` to `propose_result` with the reason; the person sees it. For compiled code, give `fails_with`, text the check prints when it fails, so a copy that doesn't compile isn't counted as caught. Use paths relative to `cwd_rel` in the command.

Give an independent reviewer the output of `tests <id> to_review --params {"test_keys":["T1"]}` (all tests without `test_keys`). Record what they said with `tests <id> review --params {"test_key":"T1","code":"<the code they read>","by":"fresh reviewer","model":"Claude Opus 5.5","same_vendor":true,"verdict":"issues","notes":"Only one speed is tried"}`; `verdict` is `no_issue` or `issues`. It is advice, never a result. It lapses when the test or its requirement is reworded. The engine cannot check who the reviewer was, so report it honestly.

`facts find` takes `source` (a web address or a project file, PDF included) and `words` (one text, or a list to match any of them), and returns the passages around them. PDF tables keep their columns, so say in `says` which one the number is in, such as typical or maximum. `facts add` takes `says` (with conditions), `value`, `unit`, `source`, `quote` and `found_by`; it is refused if the quote or the number isn't in the source. Give the number as the source prints it. Without a source it records a guess, which needs `why`. Reuse `key` to replace a fact. A passing result for a `design` test must list its `facts`, such as `["F1"]`, or `[]`; it needs a retest if one changes.

`verify` also takes `test_key`, `conditions` (setup and assumptions) and `limits` (what it does not show). A command that cannot start returns `blocked` and marks that test blocked. For a test that could not be done for another reason, use `tests <id> blocked --params {"test_key":"T1","reason":"The scope is being repaired"}`. A later result clears it.

A requirement agreed before proof kinds existed shows "Nobody has said yet what kind of proof this needs". State it with `tests <id> set_proof --params {"key":"R1","proof_needed":"device"}`. This can only raise the need; accepting weaker proof goes through `changes <id> propose`, with kind `requirement` and `proof_needed` in its details, and is the person's decision.

`tests summary` statuses: `proven` (with `provenBy`), `partial` (passed, but with weaker proof than needed), `failed`, `blocked`, `retest`, `not_tested`, `needs_approval`, `no_test`, `deviated` (the person accepted it as is).

```json
{"department":"Software","title":"Gesture detector","summary":"Implemented detector; hardware validation pending","files":["software/gestures.py"],"commit":false}
```

Record explanations with `mentor <id> record --actor external_ai --params <json>` using `department`, `headline`, `what_happened` (array), `reasoning`, `concepts` (array), `watch_out`, and `files`. This saves a host-written explanation without a model call. Do not use `mentor ask` or `mentor explain` unless explicitly passing `use_llm:false`.

For connected CAD/PCB services, inspect `connections list` and the selected project's tools/trust before calling an operation. Connector calls may reach external applications or networks, but do not require an inner LLM. Honor write approval and hardware authorization; never grant trust to bypass a pending decision.

A folder with `.buildanything/project.json` was recorded with the older standalone helper. Continue it with `python <skill>/scripts/project.py context --root <project>`; copying its events into an engine ledger is not a supported import.
