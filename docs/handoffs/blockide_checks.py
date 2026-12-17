"""Reproduces the Block IDE findings in blockide-suggestions.md. It writes only to a temporary folder and edits nothing.

    python -B blockide_checks.py <block_ide_poc folder> [project folder ...]
"""
import json
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "ide"))
import analyzer  # noqa: E402
import spec_runner  # noqa: E402

NOT_YOURS = {".venv", "venv", "site-packages", ".pio", "build", "dist", "__pycache__", ".cache", "node_modules", ".git"}
# the same list analyzer.py's command line uses
EXT = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".jsx": "javascript", ".ts": "javascript", ".tsx": "javascript",
       ".c": "c", ".h": "c", ".cpp": "c", ".cc": "c", ".cxx": "c", ".hpp": "c", ".rs": "rust", ".go": "go"}


def check(lang, sources, command=()):
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for name, text in sources.items():
            paths.append(Path(folder) / name)
            paths[-1].write_text(text, encoding="utf-8")
        found = analyzer.analyze_project([{"name": p.name, "path": str(p), "content": p.read_text(encoding="utf-8")} for p in paths], lang)
        result = spec_runner.verify_project_blocks(lang, paths, found["functions"], list(command))
        return {name: result.get(name, {}).get("status", "no result") for name in found["functions"]}


nothing = [sys.executable, "-c", "pass"]
print("1a. Wrong code, and a test command that tests nothing (should not pass):")
print("    C   ", check("c", {"m.c": "// @desc Adds\n// @example add(2, 2) => 4\nint add(int a, int b) { return a - b; }\n"}, nothing))
print("    Rust", check("rust", {"m.rs": "// @desc Adds\n// @example add(2, 2) => 4\nfn add(a: i32, b: i32) -> i32 {\n    a - b\n}\n"}, nothing))
print("    Go  ", check("go", {"m.go": "package m\n\n// @desc Adds\n// @example add(2, 2) => 4\nfunc add(a int, b int) int {\n\treturn a - b\n}\n"}, nothing))
print("1b. Second file is broken (should fail, not be missing):")
print("    Python    ", check("python", {"a.py": "# @example add(2, 2) => 4\ndef add(a, b):\n    total = a + b\n    return total\n",
                                         "b.py": "# @example double(2) => 4\ndef double(a):\n    out = a * 3\n    return out\n"}))
print("    JavaScript", check("javascript", {"a.js": "// @example add(2, 2) => 4\nfunction add(a, b) {\n  return a + b;\n}\nmodule.exports = { add };\n",
                                             "b.js": "// @example double(2) => 4\nfunction double(a) {\n  return a * 3;\n}\nmodule.exports = { double };\n"}))
print("1c. One correct JavaScript file (should pass, not be missing):")
print("    JavaScript", check("javascript", {"a.js": "// @example add(2, 2) => 4\nfunction add(a, b) {\n  return a + b;\n}\nmodule.exports = { add };\n"}))


def blocks(lang, text):
    return list(analyzer.analyze_project([{"name": "m", "path": "m", "content": text}], lang)["functions"])


print("2a. TypeScript (each should list twice):")
for label, text in {"no return type": "function twice(a: number) {", "return type": "function twice(a: number): number {",
                    "exported, return type": "export function twice(a: number): number {", "arrow": "const twice = (a: number): number => {"}.items():
    print(f"    {label:22}", blocks("javascript", text + "\n  return a * 2;\n}\n"))

JAVA = "class M {\n  static int twice(int a) {\n    int out = a * 2;\n    return out;\n  }\n}\n"
with tempfile.TemporaryDirectory() as folder:
    (Path(folder) / "M.java").write_text(JAVA, encoding="utf-8")
    done = subprocess.run([sys.executable, "-B", str(Path(sys.argv[1]).resolve() / "ide" / "analyzer.py"), folder, "--format", "json"],
                          capture_output=True, text=True, encoding="utf-8")
print("2b. Java (both should list twice):")
print("    through its language pack", blocks("java", JAVA))
print("    from the command line    ", list(json.loads(done.stdout)["functions"]) if done.returncode == 0 else done.stderr[-200:])
print("    1a again, for Java       ", check("java", {"M.java": JAVA.replace("  static", "  // @example twice(2) => 4\n  static").replace("a * 2", "a * 3")}, nothing))

for root in map(Path, sys.argv[2:]):
    read, yours, lines = Counter(), Counter(), Counter()
    for path in root.rglob("*"):
        lang = EXT.get(path.suffix.lower())
        parts = path.relative_to(root).parts
        if not lang or "node_modules" in parts or ".git" in parts or path.name.lower().startswith("test") or not path.is_file():
            continue
        read[lang] += 1
        if not NOT_YOURS.intersection(parts):
            yours[lang] += 1
            lines[lang] += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    print(f"2c and 4. {root.name}")
    print("    files the command line counts:", dict(read), "-> it analyses only", read.most_common(1)[0][0] if read else "nothing")
    print("    of those, the project's own:  ", dict(yours), "lines:", dict(lines))
