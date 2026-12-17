import datetime as D, json, re, sys
def bad(m="bad"): raise ValueError(m)
def day(s):
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s): bad("date")
    return D.date.fromisoformat(s)
def whole(v, lo):
    if type(v) is not int or v < lo: bad("number")
    return v
def money(c): return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"
def asc(s): return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in s)
def main(a):
    d = json.load(open(a[0], encoding="utf-8")); kind = a[1]
    if kind not in ("out", "balances", "refused", "debtors", "slip") or len(a) != (4 if kind == "slip" else 3): bad("args")
    end = day(a[-1]); tools = {}; members = {}
    for t in d["tools"]:
        if t["id"] in tools or not isinstance(t["name"], str): bad()
        whole(t["price_cents"], 0); whole(t["daily_cents"], 0); tools[t["id"]] = t
    for m in d["members"]:
        if m["id"] in members or not isinstance(m["name"], str): bad()
        members[m["id"]] = day(m["joined"]) if "joined" in m else None
    if kind == "slip" and a[2] not in members: bad()
    closed = {day(x) for x in d.get("closed", [])}; evs = []
    for n, e in enumerate(d["events"]):
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", e["at"]): bad()
        at = D.datetime.fromisoformat(e["at"]); k = {"return": 0, "pay": 1, "lend": 2}[e["type"]]
        if k != 1: tools[e["tool"]]
        if k != 0: members[e["member"]]
        if k == 1: whole(e["cents"], 1)
        if k == 2: whole(e["days"], 1)
        evs.append((at, k, n, e))
    out = {}; bal = dict.fromkeys(members, 0); ref = []; slip = []
    def add(m, when, what, name, c):
        if c == 0: return
        bal[m] += c
        if m == (a[2] if kind == "slip" else None): slip.append((f"{when} {what}", name, money(c)))
    for at, k, _, e in sorted(evs, key=lambda x: x[:3]):
        if at.date() > end: break
        w = at.date()
        if k == 1: add(e["member"], w, "paid", None, -e["cents"]); continue
        t = tools[e["tool"]]
        if k == 0:
            if e["tool"] not in out: ref.append(f"{e['at']} {e['tool']} notout"); continue
            m, due, lent = out.pop(e["tool"])
            n = sum(due + D.timedelta(i) not in closed for i in range(1, (w - due).days + 1))
            x2 = n * t["daily_cents"] * (4 if lent >= D.date(2026, 4, 1) else 3)
            add(m, w, "late", t["name"], min((x2 + 1) // 2, t["price_cents"])); continue
        m = e["member"]; mine = [v for v in out.values() if v[0] == m]
        lim = 2 if members[m] and (w - members[m]).days < 30 else 3
        why = "out" if e["tool"] in out else "overdue" if any(v[1] < w for v in mine) else "owes" if bal[m] > 2000 else "limit" if len(mine) >= lim else ""
        if why: ref.append(f"{e['at']} {e['tool']} {m} {why}"); continue
        due = w + D.timedelta(e["days"])
        while due in closed: due += D.timedelta(1)
        out[e["tool"]] = (m, due, w); add(m, w, "hire", t["name"], e["days"] * t["daily_cents"])
    if kind == "out": L = [f"{t} {m} {due}" + (" LATE" if end > due else "") for t, (m, due, _) in sorted(out.items(), key=lambda x: (x[1][1], x[0]))]
    elif kind == "refused": L = ref
    elif kind == "slip":
        L = [f"{h} {asc(nm)[:32 - len(h) - len(c) - 2]} {c}" if nm is not None else f"{h} {c}" for h, nm, c in slip]
        if L: L.append(f"total {money(bal[a[2]])}")
    else: L = [f"{m} {money(c)}" for m, c in sorted(bal.items(), key=lambda x: (-x[1], x[0])) if (c > 1000 if kind == "debtors" else c)]
    return "\n".join(L) or "none"
if __name__ == "__main__":
    try: text = main(sys.argv[1:])
    except Exception as e: print("error", repr(e), file=sys.stderr); sys.exit(2)
    print(text)
