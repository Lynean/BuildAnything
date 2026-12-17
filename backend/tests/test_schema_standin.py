"""Without pydantic, plans are accepted and refused the same way as with it."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CODE = """
import json, sys
if sys.argv[1] == "bare":
    sys.modules["pydantic"] = None
from buildanything import cloud, electrical_api, schema, traceability
T = {"covers": ["R1"], "title": "a", "owner": "Software", "procedure": "b", "pass_if": "c", "metric": None, "unit": None, "min": None, "max": None, "uses": []}
N = {"name": "VCC", "kind": "power", "members": [{"component": "c1", "pin": "1", "role": "power_in"}]}
cases = [(traceability.PlannedTest, x) for x in (T, {**T, "max": 3}, {**T, "max": "3.5"}, {**T, "max": "x"}, {**T, "owner": "Chef"}, {**T, "covers": "R1"}, {**T, "covers": [1]},
         {**T, "proof": "bench"}, {**T, "proof": "guess"}, {**T, "extra": 1}, {k: v for k, v in T.items() if k != "title"}, "text", {**T, "title": None})]
cases += [(electrical_api.NetIn, x) for x in (N, {**N, "members": [{"pin": "1"}]}, {**N, "nominal_v": 5}, {**N, "members": {}})]
cases += [(cloud.KeyField, x) for x in ({"id": "ok_id", "label": "x"}, {"id": "Not OK", "label": "x"}, {"id": "a", "label": "x", "secret": False})]
out = []
for model, given in cases:
    try:
        out.append(model.model_validate(given).model_dump())
    except schema.ValidationError:
        out.append("refused")
print(json.dumps([schema.BaseModel.__module__.startswith("pydantic"), out]))
"""


def test_the_stand_in_agrees_with_pydantic() -> None:
    def ask(mode: str):
        done = subprocess.run([sys.executable, "-c", CODE, mode], capture_output=True, text=True, timeout=60, cwd=Path(__file__).resolve().parents[1])
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    real, bare = ask("real"), ask("bare")
    assert real[0] and not bare[0]
    assert real[1] == bare[1] and "refused" in real[1]
