"""Builds the BuildAnything skill as one folder, engine included, and installs it or zips it for another computer.

The engine is copied from backend/buildanything each time, so there is only one version to maintain. The web app, the MCP
server and their libraries are left out. Installing replaces only files an earlier install wrote.

    python skills/package.py --install              # Claude Code, Codex and Antigravity on this computer
    python skills/package.py --zip buildanything-skill.zip
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "backend" / "buildanything"
LEFT_OUT = {"api.py", "bench_api.py", "phase3_api.py", "sync_api.py", "mcp_server.py"}
MANIFEST = "engine/files.json"


def build(target: Path) -> list[str]:
    """Writes the whole skill into an empty folder and returns its files."""
    shutil.copytree(HERE / "buildanything", target, ignore=shutil.ignore_patterns("__pycache__", "engine"), dirs_exist_ok=True)
    package = target / "engine" / "buildanything"
    package.mkdir(parents=True)
    for source in ENGINE.glob("*.py"):
        if source.name not in LEFT_OUT:
            shutil.copy2(source, package / source.name)
    shutil.copytree(ENGINE / "bench_runtime", package / "bench_runtime", ignore=shutil.ignore_patterns("__pycache__"))
    files = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    (target / MANIFEST).write_text(json.dumps(files, indent=1), encoding="utf-8")
    return files


def install(target: Path) -> int:
    with tempfile.TemporaryDirectory() as temp:
        fresh = Path(temp) / "skill"
        files = build(fresh)
        # so this computer keeps using the live source and its projects while the checkout is here
        (fresh / "engine" / "installed_from.json").write_text(json.dumps({"checkout": str(HERE.parent)}), encoding="utf-8")
        try:
            before = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = []
        for old in set(before) - set(files):
            path = (target / old).resolve()
            if target.resolve() in path.parents:
                path.unlink(missing_ok=True)
        shutil.copytree(fresh, target, dirs_exist_ok=True)
    return len(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--install", action="store_true", help="Install for Claude Code, Codex and Antigravity on this computer")
    parser.add_argument("--zip", type=Path, help="Write a zip to share; unzip it into a skills folder")
    args = parser.parse_args()
    if not args.install and not args.zip:
        parser.error("choose --install, --zip, or both")
    if args.install:
        for host in (".claude", ".codex", ".agents"):
            target = Path.home() / host / "skills" / "buildanything"
            print(f"Installed {install(target)} files to {target}")
    if args.zip:
        with tempfile.TemporaryDirectory() as temp:
            build(Path(temp) / "buildanything")
            made = shutil.make_archive(str(args.zip.resolve().with_suffix("")), "zip", temp, "buildanything")
            print(f"Wrote {made} ({Path(made).stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
