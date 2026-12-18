"""Repeatable held-out A/B benchmark harness for the BuildAnything skill.

Compares Arm A (plain agent, no skill) vs Arm B (same agent + buildanything SKILL.md) on locked held-out tasks,
grading both arms strictly with private `hidden_check.py` scripts that neither arm ever sees.

    python skills/bench/ab_eval.py --list
    python skills/bench/ab_eval.py --task t2_usage_ledger --grade-only dir_a dir_b
    python skills/bench/ab_eval.py --task t2_usage_ledger --runner codex:gpt-6.1-terra
"""
import argparse
import datetime
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_DIR = HERE / "tasks"
RESULTS_DIR = HERE / "results"
SKILL_MD = HERE.parent / "buildanything" / "SKILL.md"


def list_tasks() -> list[str]:
    return sorted(p.name for p in TASKS_DIR.iterdir() if p.is_dir() and (p / "REQUEST.md").is_file())


def grade_folder(task_name: str, work_dir: Path) -> dict:
    grader_path = TASKS_DIR / task_name / "hidden_check.py"
    if not grader_path.is_file():
        return {"ok": False, "passed": 0, "total": 1, "checks": [{"name": "grader", "ok": False, "msg": "missing hidden_check.py"}]}
    spec = importlib.util.spec_from_file_location(f"grader_{task_name}", grader_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.grade(work_dir)


def run_arm(runner: str, work_dir: Path, request_text: str, use_skill: bool) -> dict:
    tool, _, model = runner.partition(":")
    exe = shutil.which(tool)
    if not exe:
        return {"ok": False, "error": f"Runner CLI '{tool}' not found on PATH.", "elapsed_s": 0.0}
    (work_dir / "REQUEST.md").write_text(request_text, encoding="utf-8")
    if use_skill:
        local_skill = work_dir / ".buildanything_skill"
        pkg_spec = importlib.util.spec_from_file_location("ba_package", HERE.parent / "package.py")
        pkg_mod = importlib.util.module_from_spec(pkg_spec)
        pkg_spec.loader.exec_module(pkg_mod)
        pkg_mod.build(local_skill)
        prompt = (
            f"Follow the BuildAnything skill instructions in .buildanything_skill/SKILL.md "
            f"(Short path; do not ask questions, state any assumptions and build directly). "
            f"Build everything requested in REQUEST.md inside this folder."
        )
    else:
        prompt = "Build everything requested in REQUEST.md inside this folder. Do not ask questions; state any assumptions and complete the build."

    if tool == "codex":
        cmd = [exe, "exec", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(work_dir)]
        if model:
            cmd.extend(["-m", model])
        cmd.append(prompt)
    elif tool == "claude":
        cmd = [exe, "-p", prompt, "--permission-mode", "acceptEdits", "--no-session-persistence"]
        if model:
            cmd.extend(["--model", model])
        if use_skill:
            cmd.extend(["--add-dir", str(SKILL_MD.parent)])
    elif tool == "agy":
        cmd = [exe, "-p", prompt]
        if model:
            cmd.extend(["--model", model])
    else:
        return {"ok": False, "error": f"Unsupported runner '{tool}'. Use codex, claude, or agy.", "elapsed_s": 0.0}

    t0 = time.monotonic()
    try:
        done = subprocess.run(cmd, cwd=str(work_dir), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        elapsed = round(time.monotonic() - t0, 2)
        return {"ok": done.returncode == 0, "returncode": done.returncode, "elapsed_s": elapsed, "tail": (done.stdout + "\n" + done.stderr)[-800:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Timed out after 900s", "elapsed_s": round(time.monotonic() - t0, 2)}


def print_scoreboard(task_name: str, arm_a: dict, arm_b: dict) -> None:
    ga, gb = arm_a["grade"], arm_b["grade"]
    print(f"\n=== A/B Scoreboard: {task_name} ===")
    print(f"  Arm A (plain)        : {ga['passed']}/{ga['total']} hidden checks passed ({arm_a.get('elapsed_s', 0)}s)")
    print(f"  Arm B (buildanything): {gb['passed']}/{gb['total']} hidden checks passed ({arm_b.get('elapsed_s', 0)}s)")
    for label, g in (("Arm A", ga), ("Arm B", gb)):
        fails = [c for c in g.get("checks", []) if not c.get("ok")]
        if fails:
            print(f"  {label} failures:")
            for f in fails:
                print(f"    - {f['name']}: {f.get('msg', '')}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true", help="List available held-out benchmark tasks")
    p.add_argument("--task", default="", help="Task name to run (e.g. t1_bill_tracker)")
    p.add_argument("--runner", default="", help="CLI runner, e.g. codex:gpt-6.1-terra or claude:sonnet")
    p.add_argument("--grade-only", nargs=2, metavar=("ARM_A_DIR", "ARM_B_DIR"), help="Grade two existing folders without running any agent")
    args = p.parse_args()

    if args.list:
        for t in list_tasks():
            print(t)
        return 0

    if not args.task or args.task not in list_tasks():
        p.error(f"Choose --task from: {', '.join(list_tasks())}")

    if args.grade_only:
        a_dir, b_dir = Path(args.grade_only[0]), Path(args.grade_only[1])
        res_a = {"dir": str(a_dir), "grade": grade_folder(args.task, a_dir)}
        res_b = {"dir": str(b_dir), "grade": grade_folder(args.task, b_dir)}
        print_scoreboard(args.task, res_a, res_b)
        return 0

    if not args.runner:
        p.error("Provide --runner (e.g. codex:gpt-6.1-terra) or --grade-only DIR_A DIR_B")

    req_text = (TASKS_DIR / args.task / "REQUEST.md").read_text(encoding="utf-8")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_root = Path(tempfile.mkdtemp(prefix=f"ab_{args.task}_"))
    dir_a, dir_b = out_root / "arm_a_plain", out_root / "arm_b_skill"
    dir_a.mkdir(); dir_b.mkdir()

    print(f"Running {args.task} Arm A (plain) in {dir_a}...")
    run_a = run_arm(args.runner, dir_a, req_text, use_skill=False)
    run_a["grade"] = grade_folder(args.task, dir_a)

    print(f"Running {args.task} Arm B (buildanything) in {dir_b}...")
    run_b = run_arm(args.runner, dir_b, req_text, use_skill=True)
    run_b["grade"] = grade_folder(args.task, dir_b)

    print_scoreboard(args.task, run_a, run_b)
    record = {"task": args.task, "runner": args.runner, "timestamp": stamp, "work_root": str(out_root), "arm_a": run_a, "arm_b": run_b}
    out_file = RESULTS_DIR / f"{stamp}_{args.task}.json"
    out_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"Saved results to {out_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
