"""Second implementation. Check raw events against process logs and endpoints."""

from collections import defaultdict
from pathlib import Path
import json, re

events = defaultdict(list)
active = set()
for item in map(json.loads, Path("EXPERIMENTS.jsonl").read_text().splitlines()):
    k = item["id"]
    if "start" in item:
        assert not active and not events[k]
        active.add(k)
    assert k in active
    if "exit" in item:
        active.remove(k)
    events[k].append(item)
assert not active
assert all(j["exit"] == 0 and not j["errors"] for rows in events.values() for j in rows if "exit" in j)
print("No overlaps in logged server windows", len(events))
for k, items in events.items():
    data = [j for j in items if "events" in j]
    vm = [json.loads(line) for line in Path("raw", k + ".vm").read_text().splitlines()]
    sys = items[0]["start"]
    if vm:
        print(
            k,
            len(data),
            max(s["pressure"] for s in vm),
            max(s["thermal"] for s in vm),
            max(s["swap"] - sys["swap"] for s in vm),
            max(s["pages"]["Swapouts"] - sys["pages"]["Swapouts"] for s in vm),
        )
    if not data:
        continue
    log = Path("raw", k + ".log").read_text(errors="replace")
    timings = re.findall(r"\|\s+eval time =\s*([.\d]+) ms /\s*(\d+) tokens", log)
    if len(timings) != len(data):
        print("unmatched log boundaries", k, len(timings), len(data))
        continue
    for j, (ms, n) in zip(data, timings):
        assert int(n) == j["timing"]["predicted_n"] and abs(float(ms) - j["timing"]["predicted_ms"]) < 0.011
        received = sum(len(e[1]) for e in j["events"])
        if received != int(n):
            print("count mismatch", k, j["case"], received, n)
for pair in ["la lf", "lb le", "lc ld", "lg lh", "lqa lqb"]:
    if not all(i in events for i in pair.split()):
        continue
    rows = [[x for x in events[i] if "events" in x] for i in pair.split()]
    assert all(len(x) == 6 for x in rows)
    for x, y in zip(*rows):
        assert x["data"] == y["data"]
    r = sum(rows, [])
    intervals = sum(sum(len(tok) for _, tok, _ in x["events"]) - 1 for x in r)
    print(
        pair,
        "client",
        intervals / sum(x["events"][-1][0] - x["events"][0][0] for x in r),
        "wall",
        (intervals + len(r)) / sum(x["elapsed"] for x in r),
        "identical",
        sum([e[1:] for e in x["events"]] == [e[1:] for e in y["events"]] for x, y in zip(*rows)),
    )
