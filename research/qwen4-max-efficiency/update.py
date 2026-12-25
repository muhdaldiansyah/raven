import json, sys
from pathlib import Path

p = Path("STATE.json")
s = json.loads(p.read_text())
runs = {}
observed = set()
for j in map(json.loads, open("EXPERIMENTS.jsonl")):
    runs[j["id"]] = j
    if any(key in j for key in ("events", "application", "native")):
        observed.add(j["id"])
s.update(
    phase=sys.argv[1],
    next=sys.argv[2],
    running=[k for k, v in runs.items() if "exit" not in v],
    experiments=list(runs),
    failed=[k for k, v in runs.items() if v.get("errors") or v.get("exit")],
)
s["failed"] = sorted(set(s["failed"]) | (runs.keys() - observed - set(s["running"])))
s["pending"] = sys.argv[3:]
p.write_text(json.dumps(s, indent=2))
with open("PROGRESS.md", "a") as f:
    print(" ".join(sys.argv[1:]), file=f)
