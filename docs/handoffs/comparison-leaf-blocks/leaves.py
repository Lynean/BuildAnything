"""Eight small blocks: what the writer is told, a reference answer, and test inputs. Text blocks map a line to a line; number blocks map whole numbers to one."""
import random, re
T, N = "text", "numbers"
SPEC = {
"duration": (T, "Turn a duration such as 1h30m, 45s or 2h5s into whole seconds, as decimal text. It holds one or more parts; each part is a number and a unit, h, m or s. Units appear in the order h, m, s, each at most once. A number has 1 to 5 digits and no leading zero, except that 0 itself is fine. Numbers of 60 and more are allowed (90m is 5400). For anything else, including empty text, spaces or capitals, return bad."),
"squeeze": (T, "Compress text by replacing runs of the same character. A run of 3 to 9 becomes #, the run length as one digit, then the character: aaaa becomes #4a. Split longer runs into pieces of 9 from the left, then treat what is left as a run of its own: 11 a's become #9aaa. Runs of 1 or 2 stay as they are. The character # itself is always written in the compressed form, even in a run of 1 or 2: a#b becomes a#1#b. Empty text stays empty."),
"semver": (T, "The input is two version numbers separated by one space. Return <, = or > for how the first compares with the second, by Semantic Versioning 2.0 precedence. Each is MAJOR.MINOR.PATCH, optionally followed by - and dot-separated pre-release identifiers, optionally followed by + and build metadata, which is ignored. Numbers compare as numbers and can have up to 15 digits. A pre-release is lower than its release. Pre-release identifiers compare left to right: all-digit ones as numbers, others in ASCII order, all-digit below others, and if all are equal the longer list is higher. The input is always valid."),
"csv": (T, "Split one CSV line into its fields and return them joined with |. Fields are separated by commas. A field that starts with a double quote is quoted: it ends at the next lone double quote, may contain commas, and holds a double quote as two in a row. The quotes around it are not part of the field. Right after the closing quote must come a comma or the end of the line. A double quote inside a field that does not start with one is an error. For any error, including a quote that is never closed, return bad. Spaces are kept. Empty text is one empty field, so return empty text."),
"clock": (T, "The input is a 24-hour time HH:MM, a space, and a signed number of minutes, such as 23:30 +45 or 00:10 -20. Add the minutes and return the new time as HH:MM. If it falls on another day, add a space and the signed number of days moved, such as 00:15 +1 or 23:50 -1. The input is always valid, and the number can be up to 7 digits."),
"debounce": (N, "The first number is a window in milliseconds. The rest are the times of button edges, in rising order; equal times can occur. Count the presses. An edge counts as a press only if at least the window has passed since the previous edge, whether or not that previous edge counted. The first edge always counts. With no edges, or no numbers at all, return 0."),
"crc16": (N, "Return the CRC-16/MODBUS checksum of the numbers, each a byte from 0 to 255: start at 0xFFFF, polynomial 0x8005 processed bit-reversed (0xA001), no final XOR. No numbers gives 65535."),
"trimmed": (N, "Return the mean of the numbers rounded to the nearest whole number, with halves rounded away from zero (2.5 gives 3, -2.5 gives -3). If there are 3 or more numbers, first drop one copy of the smallest and one copy of the largest. No numbers gives 0. Every number is between -1000000000000 and 1000000000000, and there are at most 1000, so the sum fits in 64 bits. Do not use floating point."),
}
def duration(s):
    m = re.fullmatch(r"(?:(0|[1-9][0-9]{0,4})h)?(?:(0|[1-9][0-9]{0,4})m)?(?:(0|[1-9][0-9]{0,4})s)?", s)
    return str(sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1)))) if m and s else "bad"
def squeeze(s):
    out, i = "", 0
    while i < len(s):
        n = 1
        while n < 9 and i + n < len(s) and s[i + n] == s[i]: n += 1
        out += f"#{n}{s[i]}" if n > 2 or s[i] == "#" else s[i] * n; i += n
    return out
def semver(s):
    def key(v):
        v = v.split("+")[0]; core, _, pre = v.partition("-")
        return [int(x) for x in core.split(".")], (0, [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")]) if pre else (1, [])
    a, b = map(key, s.split(" ")); return "<" if a < b else ">" if a > b else "="
def csv(s):
    out, i = [], 0
    while True:
        f = ""
        if s[i:i + 1] == '"':
            i += 1
            while True:
                if i >= len(s): return "bad"
                if s[i] == '"':
                    if s[i + 1:i + 2] == '"': f += '"'; i += 2; continue
                    i += 1; break
                f += s[i]; i += 1
            if i < len(s) and s[i] != ",": return "bad"
        else:
            while i < len(s) and s[i] != ",":
                if s[i] == '"': return "bad"
                f += s[i]; i += 1
        out.append(f)
        if i >= len(s): return "|".join(out)
        i += 1
def clock(s):
    t, d = s.split(" "); n = int(t[:2]) * 60 + int(t[3:]) + int(d); q, r = divmod(n, 1440)
    return f"{r // 60:02d}:{r % 60:02d}" + (f" {q:+d}" if q else "")
def debounce(v):
    return sum(i == 1 or v[i] - v[i - 1] >= v[0] for i in range(1, len(v)))
def crc16(v):
    c = 0xFFFF
    for b in v:
        c ^= b
        for _ in range(8): c = c >> 1 ^ 0xA001 if c & 1 else c >> 1
    return c
def trimmed(v):
    v = sorted(v)
    if len(v) > 2: v = v[1:-1]
    if not v: return 0
    s = sum(v); q = (2 * abs(s) + len(v)) // (2 * len(v)); return q if s >= 0 else -q
HAND = {
"duration": ["1h30m", "45s", "2h5s", "90m", "", "0s", "0h0m0s", "01m", "30m1h", "1h2h", "5", "h", "1H", "1h 3m", "99999h99999m99999s", "100000s", "00s", "-1s", "1h30", "1.5h", "0m5s", "10s "],
"squeeze": ["aaaa", "a#b", "a" * 11, "a" * 12, "", "##", "###", "#" * 10, "aabbb", "a" * 9, "a" * 18, "a" * 19, "111", "a" * 10 + "#", "ab  c   d"],
"semver": ["1.0.0 1.0.0", "1.0.0-alpha 1.0.0", "1.0.0-alpha 1.0.0-alpha.1", "1.0.0-alpha.1 1.0.0-alpha.beta", "1.0.0-beta.2 1.0.0-beta.11", "1.0.0-rc.1 1.0.0-beta.11", "1.0.0+a 1.0.0+b", "1.10.0 1.9.0", "999999999999999.0.0 999999999999998.0.0", "1.0.0-a-b 1.0.0-a", "1.0.0-x.999999999999999 1.0.0-x.999999999999998", "1.0.0+x-1 1.0.0", "1.0.0-Beta 1.0.0-alpha", "1.0.0-a+b 1.0.0-a+c", "1.0.0-1a 1.0.0-2", "2.0.0-x 1.9.9"],
"csv": ["a,b,c", "", ",", '"a,b",c', '"a""b"', '"a"b', 'a"b', '"abc', '""', '"",', '""""', '"a" ,b', ' "a"', "a,,b", 'x,"y', '"a","b"', '"""",""', '"a"""'],
"clock": ["23:30 +45", "00:10 -20", "12:00 +0", "12:00 -0", "00:00 -1", "23:59 +1", "00:00 -1440", "00:00 +1440", "12:34 +9999999", "12:34 -9999999", "00:00 -1441", "05:07 +3", "10:00 -600", "10:00 -601"],
"debounce": [[], [50], [50, 0], [50, 0, 49], [50, 0, 50], [50, 0, 40, 80, 120], [50, 0, 40, 90], [0, 5, 5, 5], [1, 5, 5, 6], [10, 1000], [50, 10000000000, 10000000050]],
"crc16": [[], [0], [255], [49, 50, 51, 52, 53, 54, 55, 56, 57], [1, 3, 0, 0, 0, 10], [128], [0, 0, 0]],
"trimmed": [[], [5], [2, 3], [-2, -3], [1, 2, 100], [1, 1, 1], [-1, 0], [0, 1], [5, 1, 2, 9], [-5, -1, -2, -9], [10**12, -10**12, 10**12 - 1], [10**12] * 1000, [-(10**12)] * 1000, [-1, -1, -2, 7, -90], [3, 3, 3, 4, 4, 4], [-7, -7, -8, -8]],
}
def rand(name, r):
    w = lambda chars, a, b: "".join(r.choice(chars) for _ in range(r.randint(a, b)))
    if name == "duration": return "".join(w("0123456789", 1, 3).lstrip("0") + u if r.random() < .8 else "" for u in (r.choice(["hms", "hms", "hms", "mhs", "hss"]))) or "0"
    if name == "squeeze": return "".join(r.choice("ab#7 ") * r.choice([1, 1, 2, 3, 5, 9, 10, 12, 20]) for _ in range(r.randint(1, 5)))
    if name == "semver":
        one = lambda: ".".join(str(r.choice([0, 1, 2, 10])) for _ in range(3)) + r.choice(["", "", "-" + ".".join(r.choice(["1", "2", "10", "a", "B", "a-1", "rc"]) for _ in range(r.randint(1, 3)))]) + r.choice(["", "", "+b-1"])
        a = one(); core = re.split(r"[-+]", a)[0]
        return f"{a} {core}{one()[5:] if r.random() < .0 else r.choice(['', '-a', '-1', '-a.1', '-rc.2.1'])}" if r.random() < .7 else f"{a} {one()}"
    if name == "csv": return w('ab,," ' if r.random() < .5 else "ab, ", 0, 9) if r.random() < .6 else ",".join(r.choice(["x", "", '"p,q"', '"p""q"', '" "']) for _ in range(r.randint(1, 4)))
    if name == "clock": return f"{r.randint(0, 23):02d}:{r.randint(0, 59):02d} {r.choice([r.randint(-3000, 3000), r.randint(-9999999, 9999999)]):+d}"
    if name == "debounce": return [r.choice([0, 5, 20]), *sorted(r.randint(0, 200) for _ in range(r.randint(0, 15)))]
    if name == "crc16": return [r.randint(0, 255) for _ in range(r.randint(1, 20))]
    return [r.randint(-k, k) for k in [r.choice([4, 50, 10**12])] for _ in range(r.randint(0, 9))]
def cases(name):
    """(gate, audit): the gate decides acceptance, and a failing gate case is shown to the writer. The audit is never shown."""
    r = random.Random(name); h = HAND[name]; f = globals()[name]
    gate = h[::2] + [rand(name, r) for _ in range(15)]; audit = h[1::2] + [rand(name, r) for _ in range(150)]
    return [(x, str(f(x))) for x in gate], [(x, str(f(x))) for x in audit]
