"""External-AI Co-Builder In-the-Loop protocol for BuildAnything.

Allows an external frontier AI (Antigravity, Claude Code, Codex, etc.) to build code,
visuals, and deliverables directly in the project workspace at 5-10x speed and $0 inner-LLM
cost while staying 100% inside BuildAnything's event-sourced Engineering OS:

- Obeys Human High Authority automatically: respects the project's `hq.paused` kill-switch,
  `builder_mode` policy, and locked Human Workflow Directives.
- Logs every step, registered deliverable, and deterministic verification result into the
  project's append-only ledger (`events.jsonl`), streaming live to Mission Control GUI via SSE.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from . import cloud, evidence, files as proj_files, gates, headquarters as hq, shape, workflow, workspace
from .ledger import Actor, Ledger, LedgerError

VALID_WORK_KINDS = ("started", "step", "deliverable", "test_result", "completed", "note")


class CobuilderError(LedgerError):
    pass


def _enforce_authority(ledger: Ledger, kind: str, actor: Actor) -> None:
    """Enforce the kill-switch and builder_mode for every Co-Builder action. The caller's name never lifts them, because an
    agent chooses its own name: a person who wants work to go on resumes the project first."""
    if kind == "note":
        return
    if hq.paused(ledger.events()):
        raise CobuilderError("Project is paused by human kill-switch. Resume the project before continuing Co-Builder work.")
    bmode = workflow.builder_mode(ledger)
    if bmode == "internal_agents":
        raise CobuilderError("Project builder_mode is set to 'internal_agents' by human policy; external Co-Builder work is blocked.")


def _normalize_files(root: Path, paths: list[str] | None) -> list[str]:
    base = root.resolve()
    out: list[str] = []
    for raw in paths or []:
        text = str(raw).strip()
        if not text:
            continue
        p = Path(text)
        try:
            resolved = p.resolve() if p.is_absolute() else (base / text).resolve()
            rel = resolved.relative_to(base).as_posix()
            out.append(rel)
        except Exception:
            out.append(text.replace("\\", "/")[:200])
    return list(dict.fromkeys(out))[:40]


def summary(ledger: Ledger, limit: int = 30) -> dict[str, Any]:
    """Fold all `cobuilder.*` events into live deliverables, test results, and recent steps."""
    recent: list[dict[str, Any]] = []
    deliverables: dict[str, dict[str, Any]] = {}
    tests: list[dict[str, Any]] = []
    total = 0

    for ev in ledger.events():
        kind = ev["kind"]
        if not kind.startswith("cobuilder."):
            continue
        total += 1
        sub = kind.split(".", 1)[1]
        d = ev["data"]
        item = {
            "id": ev["id"],
            "at": ev["at"],
            "kind": sub,
            "title": str(d.get("title", "")),
            "summary": str(d.get("summary", "")),
            "department": str(d.get("department", "Software")),
            "status": str(d.get("status", "ok")),
            "files": list(d.get("files") or []),
            "metrics": dict(d.get("metrics") or {}),
            "by": str(d.get("by") or ev["actor"].get("name", "external_ai")),
        }
        recent.append(item)
        if sub == "deliverable":
            key = item["title"] or (item["files"][0] if item["files"] else ev["id"])
            deliverables[key] = item
        elif sub == "test_result":
            tests.append(item)

    return {
        "totalEvents": total,
        "deliverables": list(deliverables.values())[-20:][::-1],
        "testResults": tests[-15:][::-1],
        "recent": recent[-limit:][::-1],
    }


def context(
    ledger: Ledger,
    app_ledger: Ledger,
    cloud_store: cloud.Store,
    department: str | None = None,
) -> dict[str, Any]:
    """Single-call briefing for an external AI Co-Builder before working on a project."""
    state = ledger.state()
    events = ledger.events()
    pol = workflow.project_policy(ledger, app_ledger)
    all_enabled = workflow.directives(ledger, only_enabled=True)
    wanted_targets = {"all", "co-builder"}
    if department:
        wanted_targets.add(department.strip().lower())
    cur_gate = gates.current_gate(state)
    dirs = [
        d for d in all_enabled
        if d["target"].strip().lower() in wanted_targets and d["stage"] in ("Any", cur_gate)
    ]
    formatted_dirs = ""
    if dirs:
        lines = ["Active workflow directives (Human directives have highest authority):"]
        for d in dirs:
            tag = "HUMAN" if d["authority"] == "human" else "AI"
            lock = " [LOCKED]" if d["locked"] else ""
            lines.append(f"- [{tag}{lock}] ({d['target']} / {d['stage']}) {d['title']}: {d['instruction']}")
        formatted_dirs = "\n".join(lines)

    proj_meta = getattr(state, "project", None) or getattr(state, "meta", None) or {}
    project_trusts = {
        (t["connection"], t["operation"])
        for t in cloud_store.trusts()
        if t.get("project") == ledger.root.name
    }
    connected_tools = []
    for c in cloud_store.listing():
        if c.get("state") != "connected":
            continue
        m_dict = c.get("approved") or c.get("proposed") or {}
        ops = []
        for o in m_dict.get("operations", []):
            ops.append({
                "name": o["name"],
                "writes": bool(o.get("writes")),
                "trusted": (c["id"], o["name"]) in project_trusts,
            })
        connected_tools.append({
            "id": c["id"],
            "name": m_dict.get("name", c["id"]),
            "departments": list(m_dict.get("departments", [])),
            "operations": ops,
        })
    from . import mentor

    return {
        "projectId": ledger.root.name,
        "name": proj_meta.get("name", ""),
        "aim": proj_meta.get("aim", ""),
        "scope": proj_meta.get("scope", ""),
        "rootPath": str(ledger.root.resolve()),
        "team": shape.team(state),
        "currentGate": cur_gate,
        "currentStage": gates.stage(cur_gate, state) if cur_gate else "Complete",
        "paused": hq.paused(events),
        "canBuild": (not hq.paused(events)) and pol.get("builder_mode") != "internal_agents",
        "policy": pol,
        "directives": dirs,
        "directivesText": formatted_dirs,
        "cobuilder": summary(ledger, limit=15),
        "mentorConfig": mentor.config(ledger),
        "connectedTools": connected_tools,
        "nextAction": hq.next_action(ledger),
    }


def log_work(
    ledger: Ledger,
    *,
    kind: str,
    title: str,
    summary_text: str = "",
    files: list[str] | None = None,
    department: str = "Software",
    status: str = "ok",
    metrics: dict[str, Any] | None = None,
    actor: Actor | None = None,
    commit: bool = False,
) -> dict[str, Any]:
    """Record an external AI Co-Builder step, deliverable, or completion in the project ledger."""
    sub = kind.strip().lower()
    if sub not in VALID_WORK_KINDS:
        raise CobuilderError(f"kind must be one of: {', '.join(VALID_WORK_KINDS)}.")
    clean_title = title.strip()[:140]
    if not clean_title:
        raise CobuilderError("title is required.")
    who = actor or Actor.agent("external_ai")
    _enforce_authority(ledger, sub, who)

    norm_files = _normalize_files(ledger.root, files)
    clean_metrics = {str(k)[:60]: v for k, v in (metrics or {}).items() if isinstance(v, (int, float, str, bool))}
    ev = ledger.append(
        who,
        f"cobuilder.{sub}",
        title=clean_title,
        summary=summary_text.strip()[:1200],
        files=norm_files,
        department=department.strip()[:40] or "Software",
        status=status.strip()[:30] or "ok",
        metrics=clean_metrics,
    )
    commit_sha = None
    if commit:
        commit_sha = workspace.commit(ledger.root, f"Co-Builder: {clean_title[:64]}")
    if sub in ("deliverable", "completed"):
        from . import mentor
        mentor.schedule_for_event(ledger, ev["id"])
    return {
        "ok": True,
        "eventId": ev["id"],
        "kind": sub,
        "title": clean_title,
        "files": norm_files,
        "commit": commit_sha,
    }


def _quoted(ledger: Ledger, key: str, said: str, because: str) -> dict[str, str]:
    """Keeps a quote as the person's only when the project record holds those words; otherwise it says where it came from."""
    from . import agents

    plain = agents._plain(said)
    if plain and f" {plain} " in agents.persons_words(ledger):
        return {"person_said": said, "added_because": ""}
    if not said and not because:
        raise CobuilderError(f"{key}: give person_said (their words) or added_because (the engineering reason).")
    return {"person_said": "", "added_because": " ".join(x for x in (f'The co-builder reports the person said: "{said}".' if said else "", because) if x)}


def _start(key: str, tasks: dict[str, dict[str, Any]], above: tuple[str, ...] = ()) -> int:
    """How many tasks must finish first, along the longest chain. -1 if the chain loops."""
    if key in above:
        return -1
    earlier = [_start(d, tasks, (*above, key)) for d in (tasks[key].get("depends_on") or []) if d in tasks]
    return -1 if -1 in earlier else max(earlier, default=-1) + 1


def _task_problems(state: Any, tasks: list[dict[str, Any]]) -> list[str]:
    from . import shape

    if any(not isinstance(t, dict) or not all(isinstance(t.get(k), str) and t[k].strip() for k in ("key", "department", "title")) for t in tasks):
        return ["Each task needs key, department and title."]
    keys, team = [t["key"].strip() for t in tasks], shape.team(state)
    active = {t["fields"].get("key") for t in state.of_type("task") if t["status"] in ("proposed", "confirmed")}
    problems = [f"Task {k} is listed twice or already exists." for k in sorted({k for k in keys if keys.count(k) > 1 or k in active})]
    problems += [f"Task {t['key']}: {t['department']} isn't on this project's team ({', '.join(team)})." for t in tasks if t["department"] not in team]
    problems += [f"Task {t['key']} depends on unknown task {d}." for t in tasks for d in t.get("depends_on") or [] if d not in active | set(keys)]
    if not problems and any(_start(k, {t["key"]: t for t in tasks}) < 0 for k in keys):
        problems.append("The task dependencies go round in a circle.")
    return problems


def file_plan(
    ledger: Ledger,
    *,
    requirements: list[dict[str, Any]],
    tests: list[dict[str, Any]],
    tasks: list[dict[str, Any]] | None = None,
    actor: Actor | None = None,
) -> dict[str, Any]:
    """File requirements, the tests that would prove them and the tasks that would build them, with no model call. Everything is checked before anything is
    written, by the same rules as the app's own test planner. They are proposals: confirming them is a separate step."""
    from .schema import ValidationError

    from . import proof, traceability

    who = actor or Actor.agent("external_ai")
    _enforce_authority(ledger, "plan", who)
    tasks = list(tasks or [])
    if not requirements and not tests and not tasks:
        raise CobuilderError("Give requirements, tests or tasks.")
    state = ledger.state()
    if requirements and gates.passed(state, "G2"):
        raise CobuilderError("The requirements were already agreed for this project. Use changes propose with kind add_requirement or requirement, so what it affects is checked.")
    active = {traceability._key(r): r["fields"]["text"] for r in state.of_type("requirement") if r["status"] in ("proposed", "confirmed")}

    new: list[dict[str, str]] = []
    covering = dict(active)
    for item in requirements:
        key, text, how = (str(item.get(k) or "").strip() for k in ("key", "text", "verification"))
        if not key or not text or not how:
            raise CobuilderError("Each requirement needs key, text and verification.")
        if key in covering:
            raise CobuilderError(f"{key} already exists. Reword it with changes propose, or choose a new key.")
        covering[key] = text
        try:
            kind = proof.known(item.get("proof_needed"))
        except proof.ProofError as exc:
            raise CobuilderError(f"{key}: say what proof it needs in proof_needed. {exc}") from exc
        new.append({"key": key, "text": text, "verification": how, "proof_needed": kind,
                    **_quoted(ledger, key, str(item.get("person_said") or "").strip(), str(item.get("added_because") or "").strip())})

    optional = {"metric": None, "unit": None, "min": None, "max": None, "uses": []}
    try:
        planned = [traceability.PlannedTest.model_validate({**optional, **t}) for t in tests]
    except (ValidationError, TypeError) as exc:
        raise CobuilderError(f"A test isn't filled in correctly: {exc}") from exc
    names = traceability._known_names(state)
    problems = traceability.plan_problems(planned, covering)
    problems += [f"{t.title}: say what a pass really shows in proof ({', '.join(proof.KINDS)})." for t in planned if not t.proof]
    problems += [f"{t.title}: cover at least one requirement." for t in planned if not t.covers]
    problems += [f"{t.title}: {u} isn't a part, component or packet in this project." for t in planned for u in t.uses if u not in names]
    problems += _task_problems(state, tasks)
    if problems:
        raise CobuilderError("Nothing was filed. " + " ".join(problems))

    writer = Actor.agent("cobuilder")
    filed = [{"id": ledger.propose(writer, "requirement", **r), "key": r["key"], "type": "requirement"} for r in new]
    number = len(state.of_type("test"))
    for t in planned:
        number += 1
        filed.append({"id": ledger.propose(writer, "test", key=f"T{number}", **t.model_dump()), "key": f"T{number}", "type": "test"})
    for t in tasks:
        filed.append({"id": ledger.propose(writer, "task", weeks=1, key=t["key"].strip(), department=t["department"], title=t["title"].strip(), depends_on=list(t.get("depends_on") or []), start_week=_start(t["key"], {x["key"]: x for x in tasks})),
                      "key": t["key"].strip(), "type": "task"})
    given: dict[str, list[str]] = {}
    for t in traceability._active(ledger.state()):
        for k in t["fields"]["covers"]:
            given.setdefault(k, []).append(proof.of_test(t["fields"]))
    wanted = {**{traceability._key(r): r["fields"].get("proof_needed", "") for r in ledger.state().of_type("requirement", "proposed")}, **proof.needed(ledger)}
    return {"ok": True, "filed": filed, "withoutTest": sorted(k for k in covering if k not in given),
            "needsStrongerTest": {k: wanted[k] for k in sorted(given) if proof.short_of(wanted.get(k, ""), given[k])},
            "next": "Show the person the requirements, then confirm the ones they agree to by id."}


def _tool(command: list[str], workdir: Path) -> dict[str, str]:
    """Which program ran the check. Its digest identifies the version without trusting what the program says about itself."""
    import platform
    import shutil

    found = shutil.which(command[0]) or shutil.which(command[0], path=str(workdir))
    out = {"system": platform.platform()}
    if found:
        out["program"] = found
        try:
            out["digest"] = evidence.digest(Path(found).parent, Path(found).name)
        except (evidence.EvidenceError, OSError):
            pass
    return out


def run_verify(
    ledger: Ledger,
    *,
    command: list[str],
    cwd_rel: str = "",
    title: str = "Deterministic Verification",
    department: str = "Software",
    timeout_s: int = 120,
    files: list[str] | None = None,
    test_key: str = "",
    conditions: str = "",
    limits: str = "",
    mistakes: list[dict[str, str]] | None = None,
    fails_with: str = "",
    actor: Actor | None = None,
) -> dict[str, Any]:
    """Run a deterministic check inside the project workspace and record structured pass/fail to the ledger.

    files lists the files or folders this check covers. Their versions are stored with the result, and only a check that
    lists them can back a test result. The app ran the command, so the app records it; by says who asked.
    conditions says what setup or assumptions it ran under, and limits what it does not show. A command that can't start is
    recorded as blocked, not failed, and marks test_key blocked when one is given. mistakes are deliberate errors, each
    {file, old, new}: after a pass, the check runs again on a broken copy for each, to show it can fail."""
    from . import control, traceability

    who = actor or Actor.agent("external_ai")
    _enforce_authority(ledger, "test_result", who)
    if not command or not all(isinstance(c, str) and c.strip() for c in command):
        raise CobuilderError("command must be a non-empty list of strings.")
    try:
        workdir = proj_files.inside(ledger.root, cwd_rel) if cwd_rel.strip() else ledger.root.resolve()
    except proj_files.FilesError as exc:
        raise CobuilderError(str(exc)) from exc
    if test_key.strip():
        try:
            traceability.approved_test(ledger, test_key)
        except traceability.TraceError as exc:
            raise CobuilderError(str(exc)) from exc
    if not workdir.is_dir():
        raise CobuilderError("cwd_rel must point to a folder inside the project.")
    try:
        before = evidence.digests(ledger.root, list(files or []))
    except (evidence.EvidenceError, OSError) as exc:
        raise CobuilderError(str(exc)) from exc
    if mistakes:
        try:
            mistakes = [control.prepare(ledger.root, command, list(before), m) for m in mistakes]
        except (control.ControlError, evidence.EvidenceError, OSError, UnicodeDecodeError) as exc:
            raise CobuilderError(str(exc)) from exc
    versions = evidence.stamp(ledger)

    about = {"tool": _tool(command, workdir), "conditions": conditions.strip()[:600], "limits": limits.strip()[:600]}
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            command,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=max(5, min(600, int(timeout_s))),
        )
        ok = proc.returncode == 0
        out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        ok = False
        out = f"Timed out after {timeout_s}s: {exc}"
        exit_code = -1
    except OSError as exc:
        reason = f"{command[0][:200]} could not start: {exc}"
        ev = ledger.append(Actor.system("verify"), "cobuilder.test_result", title=title.strip()[:140] or "Verification", summary=f"BLOCKED: {reason}",
                           files=list(before), by=who.name, command=[c[:300] for c in command[:40]], output="", versions=None, file_versions={},
                           department=department.strip()[:40] or "Software", status="blocked", metrics={"ok": False}, **about)
        if test_key.strip():
            traceability.block(ledger, test_key, reason, Actor.system("verify"))
        return {"ok": False, "blocked": True, "reason": reason, "eventId": ev["id"], "canBackTests": False,
                "note": "The check never ran, so it shows neither a pass nor a failure. Install the tool or use another check."}

    elapsed = round(time.perf_counter() - t0, 2)
    if mistakes and ok:
        mistakes = list({(m["file"], m["old"], m["new"]): m for m in mistakes}.values())
        about["control"] = control.catches(ledger.root, command, workdir.relative_to(ledger.root.resolve()).as_posix(), list(before), mistakes, max(5, min(600, int(timeout_s))), fails_with)
    tail = out[-1000:] if len(out) > 1000 else out
    moved = evidence.changed_files(ledger.root, before)
    if evidence.stamp(ledger) != versions:
        moved.append("project files")
    ev = ledger.append(
        Actor.system("verify"),
        "cobuilder.test_result",
        title=title.strip()[:140] or "Verification",
        summary=f"{'PASS' if ok else 'FAIL'} (exit {exit_code}, {elapsed}s): {tail[:400]}",
        files=list(before),
        by=who.name,
        command=[c[:300] for c in command[:40]],
        output=tail,
        # Something changed while the check ran, so it's unclear which version it saw: it's kept, but can't back a result.
        versions=None if moved else versions,
        file_versions={} if moved else before,
        department=department.strip()[:40] or "Software",
        status="pass" if ok else "fail",
        metrics={"exit_code": exit_code, "seconds": elapsed, "ok": ok},
        **about,
    )
    from . import mentor
    mentor.schedule_for_event(ledger, ev["id"])
    return {
        "ok": ok,
        "exitCode": exit_code,
        "seconds": elapsed,
        "outputTail": tail,
        "eventId": ev["id"],
        "canBackTests": bool(before) and not moved,
        **({"control": {"caught": about["control"]["caught"], "why": about["control"]["why"], "missed": [t for t in about["control"]["tries"] if not t["caught"]]}} if "control" in about else {}),
        **({"note": f"Changed while the check ran: {', '.join(moved)}. Run it again to use it as evidence."} if moved else
           {} if before else {"note": "List the files or folders this check covers in files, so it can back a test result."}),
    }
