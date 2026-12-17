"""The grader must accept right answers, reject wrong ones, and the reference must agree with facts known from outside."""
import leaves, run, inspect
assert leaves.crc16([49,50,51,52,53,54,55,56,57]) == 0x4B37 and leaves.trimmed([2,3]) == 3 and leaves.trimmed([-2,-3]) == -3
order = "1.0.0-alpha 1.0.0-alpha.1 1.0.0-alpha.beta 1.0.0-beta 1.0.0-beta.2 1.0.0-beta.11 1.0.0-rc.1 1.0.0".split()
assert all(leaves.semver(f"{a} {b}") == "<" and leaves.semver(f"{b} {a}") == ">" for a, b in zip(order, order[1:]))
for n, (k, _) in leaves.SPEC.items():
    src = "import re\n" + inspect.getsource(getattr(leaves, n)).replace(f"def {n}(", "def block(", 1); g, a = leaves.cases(n)
    assert run.grade("python", k, src, g) is None and run.grade("python", k, src, a) is None, n
    assert "Wrong" in run.grade("python", k, "def block(s):\n    return 'zz'", g)
right = {"c": "long long block(const long long *v,int n){unsigned c=0xFFFF;for(int i=0;i<n;i++){c^=(unsigned)v[i];for(int k=0;k<8;k++)c=c&1?(c>>1)^0xA001:c>>1;}return c;}",
 "rust": "fn block(v:&[i64])->i64{let mut c=0xFFFFi64;for b in v{c^=b;for _ in 0..8{c=if c&1==1{(c>>1)^0xA001}else{c>>1};}}c}",
 "java": "static long block(long[] v){long c=0xFFFF;for(long b:v){c^=b;for(int k=0;k<8;k++)c=(c&1)==1?(c>>1)^0xA001:c>>1;}return c;}",
 "javascript": "function block(v){let c=0xFFFFn;for(const b of v){c^=b;for(let k=0;k<8;k++)c=c&1n?(c>>1n)^0xA001n:c>>1n;}return c;}"}
echo = {"c": "void block(const char*s,char*o){strcpy(o,s);}", "rust": "fn block(s:&str)->String{s.to_string()}", "java": "static String block(String s){return s;}", "javascript": "function block(s){return s}"}
for l, c in right.items():
    for part in leaves.cases("crc16"): assert run.grade(l, "numbers", c, part) is None, (l, run.grade(l, "numbers", c, part))
    assert "Wrong" in run.grade(l, "numbers", c.replace("A001", "A003"), leaves.cases("crc16")[0])
    same = [(x, x) for x, _ in leaves.cases("csv")[1] + leaves.cases("squeeze")[0]]
    assert run.grade(l, "text", echo[l], same) is None, (l, run.grade(l, "text", echo[l], same))
print("grader ok")
