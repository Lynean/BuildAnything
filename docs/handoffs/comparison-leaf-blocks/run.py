"""python run.py <model> : writes every block in every language with up to 3 tries, and records tries, tokens and cost."""
import json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import leaves
HERE = Path(__file__).parent; LANGS = ["python", "c", "rust", "java", "javascript"]
SIG = {"python": ("def block(s: str) -> str", "def block(v: list[int]) -> int"),
 "c": ("void block(const char *s, char *out)  /* out holds 1024 bytes */", "long long block(const long long *v, int n)"),
 "rust": ("fn block(s: &str) -> String", "fn block(v: &[i64]) -> i64"),
 "java": ("static String block(String s)", "static long block(long[] v)"),
 "javascript": ("function block(s)  // string in, string out", "function block(v)  // array of BigInt in, one BigInt out")}
SYS = "You write one small function. Reply with only its source code in the language asked for: no explanation, no code fence, no main program, no tests. Helper functions and the standard library are fine."
def program(lang, kind, code):
    n = kind == "numbers"
    if lang == "python": return "b.py", code + "\nimport sys as _s\nfor _l in _s.stdin.buffer.read().decode().split('\\n')[:-1]:\n    print(block(" + ("[int(x) for x in _l.split()]" if n else "_l") + "))\n", None
    if lang == "javascript": return "b.js", code + "\nfor (const l of require('fs').readFileSync(0,'utf8').split('\\n').slice(0,-1)) console.log(String(block(" + ("l.split(' ').filter(x=>x).map(BigInt)" if n else "l") + ")));\n", None
    if lang == "java":
        imp = "".join(x + "\n" for x in code.splitlines() if x.startswith("import ")); code = "\n".join(x for x in code.splitlines() if not x.startswith("import "))
        call = "java.util.Arrays.stream(l.trim().isEmpty()?new String[0]:l.trim().split(\" \")).mapToLong(Long::parseLong).toArray()" if n else "l"
        return "B.java", f"{imp}public class B {{\n{code}\npublic static void main(String[] a) throws Exception {{ var r=new java.io.BufferedReader(new java.io.InputStreamReader(System.in)); String l; while((l=r.readLine())!=null) System.out.println(block({call})); }}\n}}\n", ["javac", "B.java"]
    if lang == "rust": return "b.rs", code + "\nfn main(){ let mut t=String::new(); std::io::Read::read_to_string(&mut std::io::stdin(),&mut t).unwrap(); for l in t.lines(){ " + ("let v:Vec<i64>=l.split_whitespace().map(|x|x.parse().unwrap()).collect(); println!(\"{}\",block(&v));" if n else "println!(\"{}\",block(l));") + " } }\n", ["rustc", "-O", "-C", "overflow-checks=on", "-A", "warnings", "b.rs", "-o", "b.exe"]
    body = "static long long v[2000]; int n=0; char*p=l,*e; for(;;){ long long x=strtoll(p,&e,10); if(e==p)break; v[n++]=x; p=e; } printf(\"%lld\\n\",block(v,n));" if n else "static char o[1024]; memset(o,'Z',1023); block(l,o); puts(o);"
    return "b.c", "#include <stdio.h>\n#include <string.h>\n#include <stdlib.h>\n" + code + "\nint main(void){ static char l[40000]; while(fgets(l,sizeof l,stdin)){ l[strcspn(l,\"\\r\\n\")]=0; " + body + " } return 0; }\n", ["gcc", "-std=c17", "-O1", "b.c", "-o", "b.exe"]
def line(x): return " ".join(map(str, x)) if isinstance(x, list) else x
def grade(lang, kind, code, cases):
    """None when every case passes, else a message the writer can act on."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        name, src, build = program(lang, kind, code); Path(t, name).write_text(src, encoding="utf-8", newline="\n")
        if build:
            b = subprocess.run(build, cwd=t, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if b.returncode: return "It does not compile:\n" + (b.stderr or b.stdout)[:900]
        cmd = {"python": [sys.executable, "-I", name], "javascript": ["node", name], "java": ["java", "-cp", ".", "B"]}.get(lang, [str(Path(t, "b.exe"))])
        try: r = subprocess.run(cmd, cwd=t, input="".join(line(x) + "\n" for x, _ in cases).encode(), capture_output=True, timeout=30)
        except subprocess.TimeoutExpired: return "It did not finish in time."
        got = r.stdout.decode("utf-8", "replace").split("\n")[:-1]
        for i, (x, want) in enumerate(cases):
            if i >= len(got): return f"It stopped on the input {line(x)[:300]!r}: {r.stderr.decode('utf-8', 'replace').strip()[-500:]}"
            if got[i].rstrip("\r") != want: return f"Wrong on the input {line(x)[:300]!r}: expected {want!r}, got {got[i].rstrip(chr(13))[:300]!r}"
def ask(model, prompt):
    r = subprocess.run(["claude", "-p", "--model", model, "--tools", "", "--system-prompt", SYS, "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"], input=prompt, cwd=tempfile.gettempdir(), capture_output=True, text=True, encoding="utf-8", timeout=300, shell=False)
    d = json.loads(r.stdout); u = d["usage"]
    if d.get("is_error"): raise RuntimeError(d.get("result"))
    code = d["result"].strip()
    if code.startswith("```"): code = code.split("\n", 1)[1].rsplit("```", 1)[0]
    return code, {"in": u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"], "out": u["output_tokens"], "ms": d["duration_ms"]}
def one(model, name, lang):
    kind, spec = leaves.SPEC[name]; gate, audit = leaves.cases(name)
    base = f"Language: {lang}\nSignature: {SIG[lang][kind == 'numbers']}\nWhat it does: {spec}"; prompt = base; log = []
    for _ in range(3):
        code, use = ask(model, prompt); why = grade(lang, kind, code, gate); log.append({**use, "why": why, "code": code})
        if why is None: break
        prompt = f"{base}\n\nThis earlier attempt failed.\n\n{code}\n\n{why}\n\nReply with the corrected code."
    return {"model": model, "block": name, "lang": lang, "accepted": why is None, "audit": grade(lang, kind, code, audit), "tries": log}
if __name__ == "__main__":
    model = sys.argv[1]; jobs = [(n, l) for n in leaves.SPEC for l in LANGS]
    with ThreadPoolExecutor(5) as ex: rows = list(ex.map(lambda j: one(model, *j), jobs))
    (HERE / f"result_{model}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    t = [x for r in rows for x in r["tries"]]; price = {"haiku": (.1, .5), "sonnet": (2, 10)}[model]
    print(model, "first try", sum(len(r["tries"]) == 1 and r["accepted"] for r in rows), "accepted", sum(r["accepted"] for r in rows), "of", len(rows), "| accepted but wrong", sum(r["accepted"] and r["audit"] is not None for r in rows),
          "| tokens in/out", sum(x["in"] for x in t), sum(x["out"] for x in t), "| $", round(sum(x["in"] * price[0] + x["out"] * price[1] for x in t) / 1e6, 4))
    for r in rows:
        if len(r["tries"]) > 1 or r["audit"]: print(" ", r["block"], r["lang"], "accepted" if r["accepted"] else "REJECTED", [x["why"][:170] for x in r["tries"] if x["why"]], "AUDIT:", r["audit"] and r["audit"][:170])
