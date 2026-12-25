"""Only b13368, paired 25-token prompts and MTP depth one."""

from collections import defaultdict
import csv, statistics, json
from pathlib import Path

log = list(csv.reader(open("raw/timed.csv")))
starts = [i for i, x in enumerate(log) if x[:2] == ["T", "21"]]
assert len(starts) == 2
warm = log[starts[1] :]
assert [x[:2] for x in warm[:4]] == [["T", "21"], ["D", "21"], ["T", "4"], ["D", "4"]]
groups = defaultdict(list)
for role, n, site, t, u, v, rc in warm[4:]:
    assert rc == "0" and int(t) <= int(u) <= int(v)
    groups[(role, n, site)].append((int(v) - int(t)) / 1e6)
for g, values in groups.items():
    print(*g, len(values), statistics.mean(values), sum(values))
print("window_ms", (int(warm[-1][5]) - int(warm[4][3])) / 1e6)
for j in map(json.loads, Path("EXPERIMENTS.jsonl").read_text().splitlines()):
    if j["id"] in ("ctrlm", "timed", "ctrlm2") and j.get("case") == "01":
        print(j["id"], j["timing"])
