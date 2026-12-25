"""Compare repeated prompts within each long process, including prior slot state."""

import json
from pathlib import Path

d = {
    (j["id"], j["case"]): j
    for j in map(json.loads, Path("EXPERIMENTS.jsonl").read_text().splitlines())
    if "case" in j
}
for name in "la lb lc ld le lf lqa lg lh lqb kvisolate".split():
    for i in range(3):
        a, b = d[name, str(i)], d[name, str(i + 3)]
        assert a["data"] == b["data"] and not a["timing"]["cache_n"] and not b["timing"]["cache_n"]
        diff = next((n for n, (u, v) in enumerate(zip(a["events"], b["events"]), 1) if u[1] != v[1]), None)
        print(name, i, i + 3, diff)
        if diff:
            for j in (a, b):
                print(repr("".join(e[2] for e in j["events"])))
