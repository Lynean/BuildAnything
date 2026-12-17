# Suggestions for Block IDE

Written 15 December 2026 from the BuildAnything side, against `Lynean/BinaryLLM` commit `7072c81`, folder `block_ide_poc`. Nothing in Block IDE was changed. Function names are given rather than line numbers, because lines move.

**Why these matter.** The plan is for Block IDE to show the owner how a codebase works and to lead an AI straight to the block it should change. A small model (Luna first, BitLLM later) then writes leaf blocks, and BuildAnything runs the tests and records the proof. That only works if a green tick means something and the map covers the whole project.

## What to fix, in order

| # | Fix | Where | Size | Details |
| --- | --- | --- | --- | --- |
| 1 | JavaScript checks never return a result | `spec_runner.py`, `verify_js_blocks` | Small | Item 1 |
| 2 | TypeScript functions with a return type are missed | `analyzer.py`, `fn_pat` in `_analyze_brace_lang` | Small | Item 2 |
| 3 | The command line reads environments and build folders, and ignores `.java`, `.ino`, `.cjs` and language packs | `analyzer.py`, `_cli_main` | Small | Items 2 and 4 |
| 4 | Only the first Python or JavaScript file is checked | `spec_runner.py`, `verify_project_blocks` | Small | Item 1 |
| 5 | Wrong C, C++, Rust, Go and Java code shows as passed. First show `not_checked`, then run each block's own examples | `spec_runner.py`, `verify_project_blocks` | Small, then large | Item 1 |
| 6 | Only one language per project is shown | `analyzer.py`, `_cli_main`; `server.py`, `_analyze_file_bundle` | Medium | Item 2 |
| 7 | No way for an AI in the terminal to find a block | `analyzer.py` | Medium | Item 3 |
| 8 | "Run & Verify" works only on Block IDE's own code | `server.py`, `/api/verify-blocks` | Medium | Item 1 |
| 9 | A work order for each leaf block | New | Medium | Item 5 |

Fixes 1 to 7 should be in before a small model writes leaf blocks, which would otherwise learn from false passes.

## Reproduce it

Keep `blockide_checks.py` with this file. It needs Python, plus Node for the JavaScript checks (v22.20.0 was used), and writes only to a temporary folder:

```text
python -B blockide_checks.py <path to block_ide_poc> [project folder ...]
```

The project folders are optional. The ring and duck are the owner's and aren't on GitHub, so use any project that mixes languages to see checks 2c and 4. Run the script before and after each fix; each line says what it should show.

## 1. Make a green tick mean the block was tested

All in `ide/spec_runner.py`.

| Case | Expected | Actual |
| --- | --- | --- |
| C, Rust, Go or Java: the code is wrong, for example `add` subtracts, its example says `add(2, 2) => 4`, and the test command does nothing | Not a pass | `pass` |
| Python: two files, the second one broken | Second fails | Second has no result |
| JavaScript: one correct file | `pass` | No result |

Causes:

- **C, C++, Rust, Go, Java:** `verify_project_blocks` runs one command for the project, then gives every block that has an example the same status. The block's own example is never run.
- **Python, JavaScript:** only `file_paths[0]` is checked.
- **JavaScript:** `verify_js_blocks` starts Node with `-e`, where the first argument is `process.argv[1]`. The script reads `argv[2]` and `argv[3]`, so it fails, and the error is swallowed into an empty result. Reading `argv[1]` and `argv[2]` instead made the correct file pass when tried in memory.
- **Opened projects:** `/api/verify-blocks` accepts only ids listed in `PROJECTS` in `ide/server.py`, which holds just Block IDE's own interface code. Any other project gets "Unknown project", so the checks above are not yet reachable from the screen for the owner's projects. They are reachable for any tool that calls `spec_runner.py`, as a leaf writer would.

Suggested change:

1. Fix the two Node argument positions.
2. Check each block against the file it came from, not the first file.
3. For C, C++, Rust, Go and Java, generate a small test program that calls the block with its own examples. Until that exists, report the suite result for the project only.
4. Let verification run on an opened folder, with a test command the person sets and approves, since it runs that project's code.
5. Add a `not_checked` status with a reason, and show it differently from a pass. Report a runner that crashed instead of returning `{}`.

Done when: the script shows no `pass` for wrong code, `fail` for the broken second file, and `pass` for the correct JavaScript file.

## 2. Read every language in the project

The command line (`_cli_main` in `analyzer.py`) and the server (`_analyze_file_bundle`) both count files per language, keep the largest group and drop the rest without saying so. The project's own files, leaving out tests, environments and build output:

| Project | Analysed | Dropped |
| --- | --- | --- |
| Mouse ring | 12 C files, 1,147 lines | 5 Python files, 1,034 lines |
| Mini duck | 142 C files, 8,868 lines | 38 Python files, 11,077 lines, and 2 JavaScript files, 252 lines |

Both are normal for hardware projects: firmware in C, with tools and simulation in Python.

**The owner's goal is support for many languages**: Python, C/C++, JavaScript/TypeScript, Rust, Go, and more later. Supporting a language means all three of: drawing it, showing it beside the others in one project, and checking its blocks. On a small two-function program in each:

| Language | Blocks found | Each block's examples really run |
| --- | --- | --- |
| Python | Yes | First file only |
| JavaScript | Yes | No, the Node argument bug in item 1 |
| TypeScript | Only functions without a written return type, plus arrow functions | No |
| C, C++ | Yes | No, the whole suite's exit code is used |
| Rust, Go | Yes | No, same as C |
| Java | Yes through its language pack, but the command line reads no `.java` files | No, same as C |

- **TypeScript:** `function twice(a: number): number {` is missed, because the pattern `fn_pat` in `_analyze_brace_lang` expects `{` straight after `)`. Most TypeScript is written with return types, so this hides much of it.
- **Command line:** `_cli_main` has its own fixed list of extensions and ignores language packs. Use the server's `_get_ext_map`, so a new pack works everywhere.
- **Language packs** describe how to find blocks, not how to run them. Add an optional `check` section saying how to build and run one block's examples, so adding a language also adds its checking. Without one, its blocks show `not_checked`.

Suggested change: run `analyze_project` once per language and merge the results into one index, with the language on each entry. Calls between languages can wait. Until then, print what was skipped.

Done when: the duck's index lists blocks from C, Python and JavaScript, and one small sample project per language is drawn and checked by an automatic test.

## 3. Add a way to find the block to change

The index gives names, locations and child blocks, with a description only where the code has one. The ring's code has no `@desc` comments, so its index is names and line numbers. An AI asked to make the cursor less shaky has to know that `one_euro` is a smoothing filter.

The screen already has a block search (`renderSearchResults` in `ide/ui/workspace.js`), but an AI working from the terminal can't use it.

Suggested change: `analyzer.py <folder> --find "cursor smoothing"`, returning the best five blocks with a one-line description, exact file and lines, inputs and outputs, and who calls them. Plain word matching over names, comments, signatures and nearby code is a good start and needs no model. Where a description is missing, an AI could write it once and keep it in `.blockide/`, marked out of date when the code changes.

Done when: for about ten real requests on the ring and duck, the right block is in the top five. Write the requests and the right answers down before building it.

## 4. Skip code that isn't the project's

The server already skips environments and build folders with `IGNORE_DIRS`, and anything starting with a dot. The command line skips only `node_modules` and `.git`.

On the duck, the command line counts **9,765 C and 9,003 Python files**, of which 142 and 38 are the project's own. A run on the whole duck had not finished after 100 seconds, while a single firmware folder took 3.4 seconds.

Suggested change: have the command line collect files with the server's rules, shared in one place. The two extension lists also differ: the command line lacks `.ino` and `.cjs`. Afterwards, consider re-reading only files that changed.

Done when: the command line finishes on the whole duck and lists only its own code.

## 5. Export a work order for each leaf block

A small model should receive one block, not the project. Suggested contents, as one JSON file per block:

- name, language, file and lines
- signature, with input and output types and descriptions
- visible examples
- the functions, types and constants it may use
- limits, such as no allocation or a time budget
- how to build and run its check

Keep some tests out of the work order. If the writer sees every example, a weak model can pass by repeating the expected answers. The hidden tests belong with whoever checks the work, which would be BuildAnything, and a hidden failure should come back as "a hidden test failed" without its values.

Done when: a leaf block can be written and checked from its work order alone.

## What already works well

Block IDE's own tests passed when run earlier in this review. It needs no libraries, it read the ring's 115 C functions in about 0.1 seconds, and the index for the ring is about 4 KB against about 40 KB of source. Keep those.
