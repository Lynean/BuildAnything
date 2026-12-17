"""Keep standalone BuildAnything project context and command evidence on disk.

Code enforces pause checks and project-relative artifact paths; the host AI owns
engineering decisions and requirement coverage. No model, network, or app backend
is used, and this helper neither approves gates nor edits legacy app ledgers.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import uuid


class ProjectError(ValueError):
    pass


def inside(root: Path, value: str) -> Path:
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ProjectError(f"Path must stay inside project: {value}")
    return path


def folder(root: Path) -> Path:
    return inside(root, ".buildanything")


def context(root: Path) -> dict:
    config = json.loads((folder(root) / "project.json").read_text(encoding="utf-8"))
    if config.get("schema_version") != 1 or not isinstance(config.get("paused"), bool):
        raise ProjectError("Unsupported or invalid project metadata.")
    events = []
    path = inside(root, ".buildanything/events.jsonl")
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    events.append(json.loads(line))
                    events = events[-20:]
    return {"rootPath": str(root), **config, "recent": events}


def require_active(root: Path) -> None:
    if context(root)["paused"]:
        raise ProjectError("Project is paused. Read-only context is available; do not continue work.")


def record(root: Path, kind: str, **data) -> dict:
    event = {"id": uuid.uuid4().hex, "at": datetime.now(timezone.utc).isoformat(),
             "actor": "host-agent", "kind": kind, "data": data}
    with inside(root, ".buildanything/events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def initialize(args, root: Path) -> dict:
    if not args.name.strip() or not args.aim.strip():
        raise ProjectError("Name and aim must not be empty.")
    if (root / "ledger/events.jsonl").exists():
        raise ProjectError("Legacy BuildAnything ledger exists; use references/existing-projects.md.")
    target = folder(root)
    if target.exists():
        raise ProjectError("Project metadata already exists. Use context to resume it.")
    target.mkdir(parents=True)
    config = {"schema_version": 1, "name": args.name.strip(), "aim": args.aim.strip(),
              "scope": args.scope, "profile": args.profile, "paused": False, "directives": []}
    (target / "project.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    record(root, "project.created", name=config["name"], profile=args.profile)
    return context(root)


def stop_process(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()


def verify(args, root: Path) -> tuple[dict, int]:
    require_active(root)
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command or any(not part for part in command):
        raise ProjectError("Provide a command after --.")
    if not 1 <= args.timeout <= 3600:
        raise ProjectError("Timeout must be between 1 and 3600 seconds.")
    cwd = inside(root, args.cwd)
    if not cwd.is_dir():
        raise ProjectError("Verification working directory does not exist.")
    output_dir = inside(root, ".buildanything/verification")
    output_dir.mkdir(exist_ok=True)
    output = output_dir / (uuid.uuid4().hex + ".log")
    started = datetime.now(timezone.utc)
    status, exit_code, error = "failed", 1, ""
    with output.open("wb") as stream:
        try:
            process = subprocess.Popen(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                       shell=False, start_new_session=os.name != "nt")
            try:
                exit_code = process.wait(timeout=args.timeout)
                status = "passed" if exit_code == 0 else "failed"
            except subprocess.TimeoutExpired:
                stop_process(process)
                status, exit_code, error = "timeout", 124, "Command exceeded timeout."
            except BaseException:
                stop_process(process)
                record(root, "verification", title=args.title, command=command,
                       cwd=cwd.relative_to(root).as_posix(), status="interrupted",
                       log=output.relative_to(root).as_posix())
                raise
        except OSError as exc:
            error = str(exc)
    result = {"title": args.title, "command": command, "cwd": cwd.relative_to(root).as_posix(),
              "status": status, "exit_code": exit_code,
              "seconds": round((datetime.now(timezone.utc) - started).total_seconds(), 3),
              "log": output.relative_to(root).as_posix(), "error": error}
    # Evidence is recorded even if a person pauses while the command is running.
    record(root, "verification", **result)
    return result, 0 if status == "passed" else (124 if status == "timeout" else 1)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for action in ("init", "context", "log", "verify"):
        item = sub.add_parser(action)
        item.add_argument("--root", required=True, type=Path)
        if action == "init":
            item.add_argument("--name", required=True)
            item.add_argument("--aim", required=True)
            item.add_argument("--scope", default="")
            item.add_argument("--profile", choices=("rapid", "advisory", "strict"), default="advisory")
        elif action == "log":
            item.add_argument("--kind", required=True, choices=("decision", "step", "deliverable", "blocker", "completed", "note"))
            item.add_argument("--department", default="Co-Builder")
            item.add_argument("--summary", required=True)
            item.add_argument("--files", nargs="*", default=[])
        elif action == "verify":
            item.add_argument("--title", required=True)
            item.add_argument("--cwd", default=".")
            item.add_argument("--timeout", type=int, default=120)
            item.add_argument("command", nargs=argparse.REMAINDER)
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    root = args.root.resolve()
    try:
        if args.action == "init":
            result = initialize(args, root)
        elif args.action == "context":
            result = context(root)
        elif args.action == "verify":
            result, code = verify(args, root)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return code
        else:
            require_active(root)
            if not args.summary.strip():
                raise ProjectError("Summary must not be empty.")
            paths = []
            for value in args.files:
                path = inside(root, value)
                if not path.is_file():
                    raise ProjectError(f"Artifact does not exist: {value}")
                paths.append(path.relative_to(root).as_posix())
            result = record(root, args.kind, department=args.department,
                            summary=args.summary.strip(), files=paths)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ProjectError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
