"""Asks experts from other companies at fixed points of a build, and checks that every case they raised has a passing test.

Owns: copying only the named files into an empty folder, running the tester (Gemini through Antigravity's `agy`) or the
nitpicker (Terra through Codex) there read-only, and writing their answer to a file. Enforces: nothing else from the
computer is sent; each expert works in a session of its own, which is deleted once its answer is saved (kept when it
failed, so the failure can be looked into); a missing tool is reported as "Not checked", never as a clean result; `covered` fails while a case has
neither a passing test with its id nor a written reason. Non-goals: judging whether an expert is right (the request
decides, and the builder settles each point) or getting permission to send files out (ask the person first).

    python outside.py cases   --request REQUEST.md [--out CASES.md]
    python outside.py nitpick --request REQUEST.md --files PLAN.md [--out NITPICK.md]
    python outside.py review  --request REQUEST.md --files page.html more.py ... [--out REVIEW.md]
    python outside.py covered --cases CASES.md [--plan PLAN.md] --tests test_a.py ... -- <test command, verbose>

Choose other models with BUILDANYTHING_TESTER / BUILDANYTHING_NITPICKER, for example "agy:gemini-4-hydrogen-high",
"codex:gpt-6.1-terra", or "claude:sonnet". BUILDANYTHING_KEEP_SESSIONS=1 keeps the experts' sessions. Exit codes: 0 done, 1 not covered or the expert failed, 2 not checked (tool missing).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTER = os.environ.get("BUILDANYTHING_TESTER", "agy:gemini-4-hydrogen-high")
NITPICKER = os.environ.get("BUILDANYTHING_NITPICKER", "codex:gpt-6.1-terra")

CASES = """You are an expert software tester. You make a living from finding the situations that the people who built
something never thought of. REQUEST.md asks for something that has not been built yet. You see only the request, so think
about the people using it, not about code.

Invent the situations most likely to break it: dates and time, numbers, units and rounding, things done in an unexpected
order, twice, or much later, changing or deleting something other things depend on, undoing, stopping at a bad moment,
damaged or odd input, the device itself, and two rules of the request that meet. Choose ones that are likely in a year of
real use and harmful, not exotic ones.

Give 25 at most, worst first, as a JSON array and nothing else: [{"title": short, "steps": exact steps with concrete
values, "expected": the exact result the request demands, worked out carefully, "request_point": where in the request,
"certain": true if the request settles the result, false if it leaves it open}]. Don't change any files."""

NITPICK = """You are an expert nitpicker: a senior engineer whose specialty is finding what a design leaves out, gets
wrong or says in two ways, before anyone builds it. REQUEST.md is what the person asked for; the other files describe the
design. There is no code yet. Read only; change nothing; look only in this folder.
1. Every sentence of the request: what in the design makes it true? Name what nothing makes true.
2. Follow whole stories through the design (a year of use, long breaks, corrections, deletions, undo, reopening, damaged
   data, the device itself): at each step, is it decided?
3. Rules that contradict the request or each other; words that can be read two ways; every worked number: check it.
4. Things that can be created but not corrected or deleted, or the reverse.
Report only what would make the result wrong, lose something or confuse the people using it; no style, no wishes beyond
the request. Merge points with one cause. Worst first, at most 25, as a numbered list: title; the concrete case where it
goes wrong; the fix. Don't invent problems: "No problems found" is an acceptable answer."""

REVIEW = """Review the work in this folder against its request. REQUEST.md holds the request; the other files are the
work. Read only: change nothing, run nothing, don't look outside this folder.
Look for real faults: concrete steps with concrete values that give a wrong result, lose data, or leave out a point of
the request. Follow the code for each. Give for each: the exact steps, what happens, what the request says, and the file
and line. Rank by how much it would hurt the people using it. Leave out style and anything you could not trace in the
code. At most 15. "No faults found" is an acceptable answer."""


def ask(who, prompt, files, out):
    tool, _, model = who.partition(":")
    if not shutil.which(tool):
        brief = Path(out).with_suffix(".brief.txt")
        brief.write_text(prompt, encoding="utf-8")
        print(f"Not checked: {tool} is not installed. Give a fresh agent of your own the brief in {brief} and only these files: "
              + ", ".join(str(f) for f in files), file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        staged = Path(tmp) / "__answer__.txt"
        used_names: set[str] = set()
        for idx, f in enumerate(files):
            src = Path(f)
            if idx == 0:
                dst_name = "REQUEST.md"
            else:
                dst_name = src.name
                if dst_name in used_names:
                    parent_tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", src.parent.name or str(idx))
                    dst_name = f"{parent_tag}__{src.name}"
                n_dup = 2
                while dst_name in used_names:
                    dst_name = f"{n_dup}__{src.name}"
                    n_dup += 1
            used_names.add(dst_name)
            shutil.copy2(src, Path(tmp) / dst_name)
        if tool == "codex":
            cmd = [tool, "exec", "--json", "-m", model, "-s", "read-only", "--skip-git-repo-check", "-C", tmp, "-o", str(staged), prompt]
        elif tool == "claude":
            cmd = [tool, "-p", prompt, "--permission-mode", "plan", "--output-format", "json", "--tools", "Read,Glob,Grep"]
            if model:
                cmd.extend(["--model", model])
            if os.environ.get("BUILDANYTHING_KEEP_SESSIONS") != "1":
                cmd.append("--no-session-persistence")
        else:
            cmd = [tool, "-p", prompt, "--model", model, "--mode", "plan", "--sandbox", "--add-dir", tmp, "--output-format", "json"]
        try:
            done = subprocess.run(cmd, cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
        except subprocess.TimeoutExpired:
            print(f"The expert ({who}) did not answer within 20 minutes.", file=sys.stderr)
            return 1
        session = None
        if tool == "codex":
            found = re.search(r'"thread_id"\s*:\s*"([0-9a-fA-F-]{36})"', done.stdout)
            session = found and found.group(1)
        elif tool == "claude":
            try:
                said = json.loads(done.stdout[done.stdout.index("{"):])
                session = said.get("session_id")
                if done.returncode == 0 and not said.get("is_error"):
                    staged.write_text(said.get("result", ""), encoding="utf-8")
            except ValueError:
                pass
        else:
            try:
                said = json.loads(done.stdout[done.stdout.index("{"):])
                session = said.get("conversation_id")
                if done.returncode == 0 and said.get("status") == "SUCCESS":
                    staged.write_text(said.get("response", ""), encoding="utf-8")
            except ValueError:
                pass
        answer_text = staged.read_text(encoding="utf-8") if staged.exists() else ""
        if done.returncode or not answer_text.strip():
            print(f"The expert ({who}) failed" + (f"; its session {session} was kept" if session else "") + f": {(done.stderr or done.stdout)[-600:]}", file=sys.stderr)
            return 1
        Path(out).write_text(answer_text, encoding="utf-8")
    if tool != "claude":
        forget(tool, session)
    return 0


def forget(tool, session):
    """Deletes the expert's saved session once its answer is safely in a file."""
    if not session or os.environ.get("BUILDANYTHING_KEEP_SESSIONS") == "1":
        return
    cmd = [tool, "delete", "--force", session] if tool == "codex" else [tool, "conversations", "clean", "--yes", session]
    try:
        gone = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except subprocess.TimeoutExpired:
        gone = None
    if gone is None or gone.returncode:
        print(f"Note: the expert's session {session} could not be deleted; delete it with: {' '.join(cmd)}", file=sys.stderr)


def cases(args):
    raw = Path(args.out).with_name(Path(args.out).name + ".raw.json")
    code = ask(TESTER, CASES, [args.request], raw)
    if code:
        return code
    text = raw.read_text(encoding="utf-8")
    try:
        found = json.loads(text[text.index("["):text.rindex("]") + 1])
    except ValueError:
        print(f"The tester's answer was not a list; it is in {raw}.", file=sys.stderr)
        return 1
    lines = ["# Situations from an expert tester", "",
             "Invented from the request alone; the tester can be wrong, and the request decides. Each case needs a test with its "
             "id in the test's name, or a line in the plan such as `C07 no test: reason`. \"certain: false\" means the request "
             "leaves the result open and the builder chooses.", ""]
    for i, c in enumerate(found, 1):
        lines += [f"## C{i:02} {c.get('title', '')}", f"- Steps: {c.get('steps', '')}", f"- Expected: {c.get('expected', '')}",
                  f"- Request point {c.get('request_point', '?')}, certain: {str(c.get('certain', '?')).lower()}", ""]
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    raw.unlink()
    print(f"{len(found)} cases in {args.out}")
    return 0


def covered(args):
    ids = re.findall(r"^## (C\d\d)\b", Path(args.cases).read_text(encoding="utf-8"), re.M)
    plan = Path(args.plan).read_text(encoding="utf-8") if args.plan and Path(args.plan).exists() else ""
    tests = "\n".join(Path(t).read_text(encoding="utf-8", errors="replace") for t in args.tests)
    if not args.command:
        print("Give the test command after --, with an option that prints each test's name.", file=sys.stderr)
        return 2
    done = subprocess.run(args.command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = done.stdout + done.stderr
    has = lambda i, text: re.search(rf"(?<![A-Za-z0-9]){i}(?![0-9])", text)  # also finds test_C07_name
    reason = lambda i: re.search(rf"(?<![A-Za-z0-9]){i}(?![0-9])[^\n]*\bno test\s*:\s*\S", plan)
    missing = [i for i in ids if not reason(i) and not (has(i, tests) and has(i, output))]
    failing = done.returncode != 0
    if failing:
        print("The tests fail:\n" + output[-1500:])
    if missing:
        named = any(has(i, tests) for i in missing) and not any(has(i, output) for i in ids)
        print("Not covered: " + ", ".join(missing) + (". The test run doesn't print test names; use its verbose option." if named else ""))
    if not failing and not missing:
        print(f"Every case is covered ({len(ids)}), and the tests pass.")
    return 1 if failing or missing else 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["cases", "nitpick", "review", "covered"])
    p.add_argument("--request"); p.add_argument("--files", nargs="+", default=[]); p.add_argument("--out")
    p.add_argument("--cases"); p.add_argument("--plan"); p.add_argument("--tests", nargs="+", default=[])
    argv = sys.argv[1:]
    command = argv[argv.index("--") + 1:] if "--" in argv else []
    args = p.parse_args(argv[:argv.index("--")] if "--" in argv else argv)
    args.command = command
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.what == "covered":
        if not args.cases or not args.tests:
            p.error("covered needs --cases and --tests")
        return covered(args)
    if not args.request or not Path(args.request).exists():
        p.error("give the request file with --request")
    missing = [f for f in args.files if not Path(f).is_file()]
    if missing:
        p.error("no such file: " + ", ".join(missing))
    if args.what == "cases":
        args.out = args.out or "CASES.md"
        return cases(args)
    if not args.files:
        p.error(f"{args.what} needs --files")
    args.out = args.out or ("NITPICK.md" if args.what == "nitpick" else "REVIEW.md")
    prompt = NITPICK if args.what == "nitpick" else REVIEW
    code = ask(NITPICKER, prompt, [args.request, *args.files], args.out)
    if not code:
        print(f"Answer in {args.out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
