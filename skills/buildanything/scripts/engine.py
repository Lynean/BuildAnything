"""Runs BuildAnything's engine command line from any folder, with Python 3.11 or newer and nothing else installed.

Uses, in order: the copy named by BUILDANYTHING_HOME, the source checkout this skill was installed from if it's still
there, then the engine packaged with the skill. Optional Mentor model calls are switched off. It only passes commands on;
it decides nothing itself.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

PACKAGED = Path(__file__).resolve().parents[1] / "engine"


def is_checkout(folder):
    return (folder / "skills/buildanything/engine/buildanything/cli.py").is_file() or (folder / "backend/buildanything/cli.py").is_file()


def checkouts():
    yield from Path(__file__).resolve().parents
    try:
        yield Path(json.loads((PACKAGED / "installed_from.json").read_text(encoding="utf-8"))["checkout"])
    except (OSError, ValueError, KeyError):
        pass


def locate():
    """(folder to import the engine from, Python to run it with, default projects folder)"""
    named = os.environ.get("BUILDANYTHING_HOME")
    if named:
        home = Path(named)
        if not is_checkout(home):  # named explicitly, so never quietly use another copy
            raise SystemExit("BUILDANYTHING_HOME doesn't point to a BuildAnything folder.")
        eng = home / "skills/buildanything/engine" if (home / "skills/buildanything/engine/buildanything/cli.py").is_file() else home / "backend"
        return eng, sys.executable, home / "projects"
    if (PACKAGED / "buildanything/cli.py").is_file():
        home = next((c for c in checkouts() if (c / "projects").is_dir()), None)
        projects = (home / "projects") if home else (Path.home() / "BuildAnything" / "projects")
        return PACKAGED, sys.executable, projects
    raise SystemExit("This copy of the skill has no engine in it. Install it again from the packaged version.")


def main():
    if sys.version_info < (3, 11):
        raise SystemExit(f"The engine needs Python 3.11 or newer; this is {sys.version.split()[0]}.")
    code, python, projects = locate()
    env = {**os.environ, "BUILDANYTHING_MENTOR_LOCAL_ONLY": "1", "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": os.pathsep.join(p for p in (str(code), os.environ.get("PYTHONPATH", "")) if p)}
    args = sys.argv[1:]
    if not any(a == "--data-dir" or a.startswith("--data-dir=") for a in args) and not env.get("BUILDANYTHING_DATA"):
        args = ["--data-dir", str(projects), *args]
    return subprocess.run([python, "-m", "buildanything.cli", *args], env=env).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError as exc:
        print(f"The engine could not start: {exc}", file=sys.stderr)
        raise SystemExit(3) from exc
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            raise SystemExit(3) from exc
        raise
