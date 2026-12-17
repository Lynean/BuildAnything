"""python check.py <folder> <1|2>. Expected answers are written by hand; random plans are compared with reference.py."""
import json, random, subprocess, sys, tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
here = Path(__file__).parent; prog = Path(sys.argv[1]) / "desk.py"; stage = int(sys.argv[2])
if len(sys.argv) > 3: prog = here / "reference.py"
tmp = Path(tempfile.mkdtemp()); jobs = []; nfile = [0]
def run(p, plan, args, raw=None):
    nfile[0] += 1; f = tmp / f"e{nfile[0]}.json"; f.write_bytes(raw if raw is not None else json.dumps(plan).encode())
    r = subprocess.run([sys.executable, "-B", str(p), str(f), *args], capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "replace").replace("\r\n", "\n"), r.stderr.decode("utf-8", "replace")
T = lambda i="T1", n="Drill", p=4500, d=155: {"id": i, "name": n, "price_cents": p, "daily_cents": d}
def base(ev, tools=None, closed=(), members=None):
    return {"tools": tools or [T()], "members": members or [{"id": "M1", "name": "Ana Perez"}, {"id": "M2", "name": "Bo"}], "closed": list(closed), "events": ev}
lend = lambda at, t="T1", m="M1", d=3: {"at": at, "type": "lend", "tool": t, "member": m, "days": d}
back = lambda at, t="T1": {"at": at, "type": "return", "tool": t}
pay = lambda at, c, m="M1": {"at": at, "type": "pay", "member": m, "cents": c}
def ok(n, plan, args, want): jobs.append((n, plan, args.split(), want, None))
def no(n, plan, args="out 2026-03-10", raw=None): jobs.append((n, plan, args.split(), 2, raw))
A = [lend("2026-03-01T10:00")]
ok("charge on lending", base(A), "balances 2026-03-01", "M1 4.65")
ok("out, on the due date", base(A), "out 2026-03-04", "T1 M1 2026-03-04")
ok("out, late", base(A), "out 2026-03-05", "T1 M1 2026-03-04 LATE")
ok("due date moves past closed days", base(A, closed=["2026-03-04", "2026-03-05"]), "out 2026-03-06", "T1 M1 2026-03-06")
ok("later events ignored", base(A + [pay("2026-03-02T00:00", 465)]), "balances 2026-03-01", "M1 4.65")
ok("no late fee while still out", base(A), "balances 2026-03-20", "M1 4.65")
ok("late, half cent up", base(A + [back("2026-03-05T09:00")]), "balances 2026-03-05", "M1 6.98")
ok("late, rounded once on the total", base(A + [back("2026-03-07T09:00")]), "balances 2026-03-07", "M1 11.63")
ok("closed days aren't late days", base(A + [back("2026-03-07T09:00")], closed=["2026-03-05", "2026-03-06"]), "balances 2026-03-07", "M1 6.98")
ok("back on the due date", base(A + [back("2026-03-04T23:59")]), "balances 2026-03-07", "M1 4.65")
ok("late fee capped at the price", base(A + [back("2026-03-20T09:00")], [T(p=500)]), "balances 2026-03-20", "M1 9.65")
ok("overpaid and order", base([pay("2026-03-01T10:00", 300), lend("2026-03-01T10:00", m="M2")]), "balances 2026-03-01", "M2 4.65\nM1 -3.00")
three = [T(f"T{i}", d=100) for i in range(1, 6)]
L = [lend(f"2026-03-01T10:0{i}", f"T{i}") for i in range(1, 5)]
ok("limit of 3", base(L, three), "refused 2026-03-01", "2026-03-01T10:04 T4 M1 limit")
ok("out beats the rest", base([*L[:3], lend("2026-03-01T11:00", "T1")], three), "refused 2026-03-01", "2026-03-01T11:00 T1 M1 out")
ok("overdue beats owes", base([lend("2026-03-01T10:00", d=30), lend("2026-04-10T10:00", "T2")], [T(), T("T2")]), "refused 2026-04-10", "2026-04-10T10:00 T2 M1 overdue")
ok("owes over 20", base([lend("2026-03-01T10:00", d=13), lend("2026-03-01T11:00", "T2")], [T(), T("T2")]), "refused 2026-03-01", "2026-03-01T11:00 T2 M1 owes")
ok("exactly 20 is fine", base([lend("2026-03-01T10:00", d=20), lend("2026-03-01T11:00", "T2", d=1)], three), "refused 2026-03-01", "none")
ok("return of a tool not out", base([back("2026-03-01T10:00")]), "refused 2026-03-01", "2026-03-01T10:00 T1 notout")
ok("same minute: return, pay, lend", base([lend("2026-03-04T10:00", m="M2"), back("2026-03-04T10:00"), *A]), "out 2026-03-04", "T1 M2 2026-03-07")
ok("out order", base([lend("2026-03-01T10:00", "T3", d=5), lend("2026-03-01T10:01", "T2", d=2), lend("2026-03-01T10:02", "T1", d=5)], three), "out 2026-03-01", "T2 M1 2026-03-03\nT1 M1 2026-03-06\nT3 M1 2026-03-06")
ok("nothing to list", base([]), "out 2026-03-01", "none")
for n, p in {"unknown tool": base([lend("2026-03-01T10:00", "T9")]), "unknown member": base([pay("2026-03-01T10:00", 1, "M9")]), "bad event after the date": base([pay("2027-03-01T10:00", 1, "M9")]), "days 0": base([lend("2026-03-01T10:00", d=0)]), "cents as text": base([pay("2026-03-01T10:00", "5")]), "days true": base([lend("2026-03-01T10:00", d=True)]),
             "repeated tool": base([], [T(), T()]), "repeated member": base([], members=[{"id": "M1", "name": "a"}] * 2), "bad event time": base([pay("2026-03-01T25:00", 1)]), "unknown event type": base([{"at": "2026-03-01T10:00", "type": "swap", "tool": "T1"}]), "bad closed date": base([], closed=["2026-02-30"]), "missing price": base([], [{"id": "T1", "name": "x", "daily_cents": 1}])}.items(): no(n, p)
no("unknown report", base([]), "nope 2026-03-01"); no("bad date", base([]), "out 2026-3-1"); no("impossible date", base([]), "out 2026-02-30"); no("no date", base([]), "out"); no("not JSON", None, raw=b"{"); no("a list", [])
S1 = len(jobs)
if stage == 2:
    ok("example slip", base(A + [back("2026-03-05T09:00"), pay("2026-03-05T09:01", 500)]), "slip M1 2026-03-05", "2026-03-01 hire Drill 4.65\n2026-03-05 late Drill 2.33\n2026-03-05 paid -5.00\ntotal 1.98")
    ok("new late rate from 1 April", base([lend("2026-04-01T10:00"), back("2026-04-05T10:00")]), "balances 2026-04-05", "M1 7.75")
    ok("lent before 1 April keeps the old rate", base([lend("2026-03-31T10:00"), back("2026-04-04T10:00")]), "balances 2026-04-05", "M1 6.98")
    ok("new rate still capped at the price", base([lend("2026-04-01T10:00"), back("2026-04-30T10:00")], [T(p=500)]), "balances 2026-04-30", "M1 9.65")
    ok("new rate skips closed days", base([lend("2026-04-01T10:00"), back("2026-04-06T10:00")], closed=["2026-04-05"]), "balances 2026-04-06", "M1 7.75")
    J = lambda d: [{"id": "M1", "name": "Ana Perez", "joined": d}]
    ok("joined 29 days ago: 2 tools", base(L, three, members=J("2026-01-31")), "refused 2026-03-01", "2026-03-01T10:03 T3 M1 limit\n2026-03-01T10:04 T4 M1 limit")
    ok("joined 30 days ago: 3 tools", base(L, three, members=J("2026-01-30")), "refused 2026-03-01", "2026-03-01T10:04 T4 M1 limit")
    no("bad joined date", base([], members=J("soon")))
    M = [{"id": f"M{i}", "name": f"Name{i}"} for i in (1, 2, 3, 10)]
    D4 = base([lend("2026-03-01T10:00", "T1", "M1", 10), lend("2026-03-01T10:00", "T2", "M2", 11), lend("2026-03-01T10:00", "T3", "M3", 15), lend("2026-03-01T10:00", "T4", "M10", 11)], three, members=M)
    ok("debtors: over 10, biggest first, then id", D4, "debtors 2026-03-01", "M3 15.00\nM10 11.00\nM2 11.00")
    ok("debtors: nobody", base(A), "debtors 2026-03-01", "none")
    ok("slip: long name cut, never the amount", base(A, [T(n="Extra-long-hedge-trimmer")]), "slip M1 2026-03-01", "2026-03-01 hire Extra-long- 4.65\ntotal 4.65")
    ok("slip: plain ASCII", base(A, [T(n="S\u00e4ge \u2116")]), "slip M1 2026-03-01", "2026-03-01 hire S?ge ? 4.65\ntotal 4.65")
    ok("slip: nothing", base(A), "slip M2 2026-03-05", "none")
    ok("slip: refused lending left out", base(A + [lend("2026-03-01T11:00", m="M2")]), "slip M2 2026-03-05", "none")
    ok("slip: up to the date", base(A + [pay("2026-03-03T10:00", 100)]), "slip M1 2026-03-02", "2026-03-01 hire Drill 4.65\ntotal 4.65")
    ok("slip: balanced account still listed", base(A + [pay("2026-03-03T10:00", 465)]), "slip M1 2026-03-03", "2026-03-01 hire Drill 4.65\n2026-03-03 paid -4.65\ntotal 0.00")
    no("slip: unknown member", base([]), "slip M9 2026-03-01"); no("slip: no member", base([]), "slip 2026-03-01")
def rnd(seed):
    r = random.Random(seed); ev = []
    for _ in range(40):
        at = f"2026-{r.choice(['03', '04'])}-{r.randint(1, 30):02d}T{r.randint(9, 11):02d}:0{r.randint(0, 2)}"
        ev.append(r.choice([lambda: lend(at, f"T{r.randint(1, 6)}", f"M{r.randint(1, 3)}", r.randint(1, 8)), lambda: back(at, f"T{r.randint(1, 6)}"), lambda: pay(at, r.randint(1, 1500), f"M{r.randint(1, 3)}")])())
    ms = [{"id": f"M{i}", "name": f"Name{i}"} for i in (1, 2, 3)]
    if stage == 2: ms[0]["joined"] = "2026-03-01"; ms[1]["joined"] = "2025-01-01"
    p = base(ev, [T(f"T{i}", r.choice(["Saw", "Very long ladder thing", "B\u00f6hrer"]), r.randint(200, 3000), r.randint(50, 400)) for i in range(1, 7)], [f"2026-03-{x:02d}" for x in r.sample(range(1, 31), 8)], ms)
    if stage == 1:  # the old late rate only: keep every lending before April
        p["events"] = [e for e in ev if e["type"] != "lend" or e["at"] < "2026-04"]
    return p
if stage and len(sys.argv) < 4:
    for s in range(8):
        p = rnd(s)
        for rep in ["out", "balances", "refused"] + (["debtors", "slip M1"] if stage == 2 else []):
            a = f"{rep} 2026-0{3 + s % 2}-{20 + s}"; jobs.append((f"busy month {s} {rep}", p, a.split(), run(here / "reference.py", p, a.split())[1].rstrip("\n"), None))
def one(j):
    n, plan, args, want, raw = j
    try: c, o, e = run(prog, plan, args, raw)
    except Exception as x: return n, False, repr(x)
    if want == 2: return n, c == 2 and not o and len(e.strip().splitlines()) == 1, f"exit {c} out={o[:60]!r} err={e[-80:]!r}"
    return n, c == 0 and o.rstrip("\n") == want, f"want {want!r} got {o[:200]!r} {e[-80:]!r}"
res = [one(j) for j in jobs]
named = [r for r in res if not r[0].startswith("busy")]; busy = [r for r in res if r[0].startswith("busy")]
print(f"named {sum(r[1] for r in named)} of {len(named)}; busy months {sum(r[1] for r in busy)} of {len(busy)}")
for n, g, w in res:
    if not g: print("FAIL", n, "|", w[:330])
