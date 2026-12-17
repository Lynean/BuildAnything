"""Firmware host tests: a board's own unit tests, built with the laptop's g++ and run, from a list the department writes.

The list is data, firmware/<device>/host_tests.json, so any board and any test layout works without app changes:
{"include": ["include", "src"], "bench_runtime": true, "tests": [{"name": "...", "sources": ["src/mid/*.cpp"],
"exclude": ["*_test.cpp"], "defines": ["X_TEST"], "args": ["..."]}]}. Code enforces: sources stay inside the board's folder,
builds go to a scratch folder, each program has a time limit and a clean environment, and results go to the ledger as
ci.result "HostTests:<device>". Same trust as the bench (it also compiles and runs the firmware here). Non-goal: it never
flashes or talks to hardware.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import bench

MANIFEST = "host_tests.json"
RUN_SECONDS = 60
BUILD_SECONDS = 300
MAX_TESTS = 40


class HostTestError(Exception):
    pass


def manifest_path(root: Path, device: str) -> Path:
    return Path(root) / "firmware" / device / MANIFEST


def _inside(base: Path, rel: str) -> list[Path]:
    clean = rel.strip().replace("\\", "/").lstrip("/")
    if not clean or ".." in Path(clean).parts:
        raise HostTestError(f"{rel!r} must be a path inside the board's folder.")
    found = sorted(p for p in base.glob(clean) if p.is_file()) if any(c in clean for c in "*?[") else [base / clean]
    for p in found:
        if base.resolve() not in p.resolve().parents:
            raise HostTestError(f"{rel!r} leaves the board's folder.")
    return found


def load(root: Path, device: str) -> dict[str, Any]:
    path = manifest_path(root, device)
    if not path.is_file():
        raise HostTestError(f"firmware/{device}/{MANIFEST} doesn't exist yet. Write it with the list of host tests (see save_host_tests).")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise HostTestError(f"{MANIFEST} isn't valid JSON: {exc}") from exc
    tests = data.get("tests") or []
    if not isinstance(tests, list) or not tests:
        raise HostTestError(f"{MANIFEST} lists no tests.")
    if len(tests) > MAX_TESTS:
        raise HostTestError(f"Keep it to {MAX_TESTS} tests.")
    return data


TEST_FILE = re.compile(r"(^|_)test(_|\.)|_test\.c(pp)?$", re.I)


def unregistered(root: Path, device: str, paths: list[str]) -> list[str]:
    """Test files among paths (board-relative) that no host test builds yet. Whoever wrote them registers them with set_host_test."""
    base = Path(root) / "firmware" / device
    try:
        tests = load(root, device)["tests"]
    except HostTestError:
        tests = []
    covered: set[Path] = set()
    for test in tests:
        for rel in test.get("sources") or []:
            try:
                covered |= {p.resolve() for p in _inside(base, rel)}
            except HostTestError:
                continue
    return [p for p in paths if TEST_FILE.search(Path(p).name) and Path(p).suffix in (".c", ".cpp") and (base / p).resolve() not in covered]


UNDEFINED = re.compile(r"undefined reference to `(?:[\w:]+::)?(\w+)\(")
MAIN = re.compile(r"^\s*int\s+main\s*\(", re.M)


def _missing_sources(base: Path, output: str, sources: list[Path], patterns: list[str], excluded: set[Path]) -> list[Path]:
    """Board files that define what the linker couldn't find, for a test whose list simply left them out. A file the test
    excludes on purpose (to put its own fake in its place) or one with its own main() is never added."""
    names = sorted(set(UNDEFINED.findall(output)))
    if not names:
        return []
    have = {p.resolve() for p in sources}
    found: list[Path] = []
    for path in sorted(p for p in base.glob("src/**/*") if p.suffix in (".c", ".cpp") and p.is_file()):
        if path.resolve() in have or path.resolve() in excluded or any(path.match(pat) for pat in patterns):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if MAIN.search(text):
            continue
        if any(re.search(rf"^[\w\s\*&:<>,]*\b{re.escape(n)}\s*\([^;{{]*\)\s*(?:const\s*)?\{{", text, re.M) for n in names):
            found.append(path)
    return found


def _build(gpp: str, defines: list[str], includes: list[Path], sources: list[Path], exe: Path, out_dir: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    cmd = [gpp, "-std=gnu++17", "-O0", "-g0", *defines, *[f"-I{p}" for p in includes], *map(str, sources), "-o", str(exe)]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=BUILD_SECONDS, cwd=out_dir, env=env)


def run(root: Path, device: str, only: Any = "") -> dict[str, Any]:
    """Builds and runs each listed test (only: a name, part of one, a list or a comma-separated string of them).
    Returns {"ok", "passed", "failed", "results": [{name, ok, stage, output}]}."""
    wanted = [w.strip() for w in (only if isinstance(only, (list, tuple)) else str(only or "").split(",")) if str(w).strip()]
    gpp = bench.compiler()
    if not gpp:
        return {"ok": False, "ran": False, "passed": 0, "failed": 0, "results": [], "summary": "No laptop C++ compiler (g++) was found."}
    base = (Path(root) / "firmware" / device).resolve()
    data = load(root, device)
    includes = [p for rel in data.get("include") or [] for p in _inside(base, rel)]
    if data.get("bench_runtime"):
        includes.append(bench.RUNTIME)
    out_dir = Path(root) / ".cache" / "host_tests" / device
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    from . import connectors as conn

    env = conn.clean_environment()
    results: list[dict[str, Any]] = []
    repaired: dict[str, list[str]] = {}  # test name -> files added because its list left out what it links against
    for test in data["tests"]:
        name = "".join(c for c in str(test.get("name", "")) if c.isalnum() or c in "-_")[:60]
        if not name or (wanted and not any(w in name for w in wanted)):
            continue
        try:
            excluded = {p.resolve() for rel in test.get("exclude_files") or [] for p in _inside(base, rel)}
            patterns = [str(x) for x in test.get("exclude") or []]
            sources: list[Path] = []  # exclude filters what a glob matched; a file named outright is always built
            for rel in test.get("sources") or []:
                globbed = any(c in str(rel) for c in "*?[")
                for p in _inside(base, rel):
                    if not (globbed and (p.resolve() in excluded or any(p.match(pat) for pat in patterns))) and p not in sources:
                        sources.append(p)
        except HostTestError as exc:
            results.append({"name": name, "ok": False, "stage": "list", "output": str(exc)})
            continue
        if not sources:
            results.append({"name": name, "ok": False, "stage": "list", "output": "No source files matched."})
            continue
        exe = out_dir / f"{name}.exe"
        defines = [f"-D{d}" for d in test.get("defines") or [] if str(d).replace("_", "").replace("=", "").replace(".", "").isalnum()]
        added: list[Path] = []
        try:
            built = _build(gpp, defines, includes, sources, exe, out_dir, env)
            for _round in range(2):  # a test list that only left a file out is fixed here, not sent back to a department
                more = [] if built.returncode == 0 else _missing_sources(base, built.stdout + built.stderr, sources + added, patterns, excluded)
                if not more:
                    break
                retry = _build(gpp, defines, includes, sources + added + more, exe, out_dir, env)
                if retry.returncode != 0 and len(UNDEFINED.findall(retry.stdout + retry.stderr)) >= len(UNDEFINED.findall(built.stdout + built.stderr)):
                    break  # adding them didn't help, so leave the list as the department wrote it
                added += more
                built = retry
        except subprocess.TimeoutExpired:
            results.append({"name": name, "ok": False, "stage": "build", "output": f"The build took over {BUILD_SECONDS} s."})
            continue
        if added and built.returncode == 0:  # only a repair that makes the test build is kept; a partial one isn't saved
            repaired[name] = [p.relative_to(base).as_posix() for p in added]
            test["sources"] = list(test.get("sources") or []) + repaired[name]
        if built.returncode != 0:
            errors = [re.sub(r"^.*?ld(?:\.exe)?: (?:[A-Za-z]:)?[^:]*\.o:", "", line).strip()[:240] for line in (built.stdout + built.stderr).splitlines()
                      if ("error" in line or "undefined reference" in line or "multiple definition" in line) and "collect2" not in line][:8]
            results.append({"name": name, "ok": False, "stage": "build", "output": "\n".join(errors)[:1500] or "The build failed."})
            continue
        try:
            done = subprocess.run([str(exe), *map(str, test.get("args") or [])], capture_output=True, text=True, timeout=RUN_SECONDS,
                                  cwd=out_dir, env=env, input=str(test.get("stdin", "")))
        except subprocess.TimeoutExpired:
            results.append({"name": name, "ok": False, "stage": "run", "output": f"Stopped after {RUN_SECONDS} s."})
            continue
        tail = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()][-12:]
        results.append({"name": name, "ok": done.returncode == 0, "stage": "run", "exit": done.returncode, "output": "\n".join(tail)[:1500]})
    if repaired:  # keep the repair, so the next run (and the department reading the list) starts from it
        manifest_path(root, device).write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")
    passed = sum(r["ok"] for r in results)
    failed = len(results) - passed
    if not results:
        names = [str(t.get("name", "")) for t in data["tests"]]
        why = f"No test name contains {', '.join(wanted)}. The tests are: {', '.join(names)}." if wanted else "The manifest lists no tests."
        return {"ok": False, "ran": False, "passed": 0, "failed": 0, "results": [], "summary": why}
    out = {"ok": bool(results) and failed == 0, "ran": True, "passed": passed, "failed": failed, "results": results,
           "summary": f"{passed} passed, {failed} failed (built with g++ on this laptop; no hardware tested)."}
    if repaired:
        out["repaired"] = repaired
        out["summary"] += " Added to the test list, because a test linked against them but didn't list them: " + "; ".join(f"{t}: {', '.join(f)}" for t, f in repaired.items()) + "."
    return out


def record(ledger: Any, device: str, result: dict[str, Any]) -> None:
    from . import ci

    problems = [f"{r['name']} ({r['stage']}): {r['output'].splitlines()[-1] if r['output'] else 'failed'}"[:300] for r in result.get("results", []) if not r["ok"]]
    if not result.get("ran"):
        problems = [result.get("summary", "Couldn't run.")]
    outputs = [{"name": r["name"], "ok": r["ok"], "tail": "\n".join((r.get("output") or "").splitlines()[-3:])} for r in result.get("results", [])]
    if result.get("repaired"):
        from .ledger import Actor

        ledger.append(Actor.system("host_tests"), "firmware.host_tests_repaired", device=device, added=result["repaired"])
    ci.record(ledger, f"HostTests:{device}", fingerprint(ledger.root, device), bool(result.get("ok")), problems, ran=bool(result.get("ran")), outputs=outputs)


def fingerprint(root: Path, device: str) -> str:
    import hashlib

    base = Path(root) / "firmware" / device
    h = hashlib.sha256()
    for p in sorted(base.rglob("*")):
        if p.is_file() and p.suffix in (".c", ".cpp", ".h", ".hpp", ".json") and ".pio" not in p.parts:
            h.update(p.relative_to(base).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]
