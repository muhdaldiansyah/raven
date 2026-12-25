"""Validate matched transfer trials. MiB refers to useful payload only."""
import csv
import statistics
import sys
from collections import defaultdict

runs = defaultdict(list)
for i, path in enumerate(sys.argv[1:]):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 36
    assert len({(r["layer"],r["order"]) for r in rows})==36
    for r in rows:
        runs[r["method"], r["readers"]].append({k:int(v) for k,v in r.items() if k!="method"})
    print(path, sum(int(r["bytes"]) for r in rows)/6/(1<<20), "MiB/condition")

base = runs['pread','4']
assert len(runs)==6
for method,rows in sorted(runs.items()):
    assert len(rows)==len(base) and all((a['layer'],a['bytes'])==(b['layer'],b['bytes']) for a,b in zip(rows,base))
    for i in range(len(rows)//6):
        assert sorted(r['order'] for r in rows[i*6:i*6+6])==list(range(6))
    values = [r["total_ns"] for r in rows]
    times = [sum(values[i:i+6])/1e6 for i in range(0,len(rows),6)]
    print(*method,*(round(x,4) for x in times),
          round(statistics.median(values)/1000,2),
          sum(a["total_ns"]<b["total_ns"] for a,b in zip(rows,base)),
          *(round(statistics.mean(r[k] for r in rows)/1000,2) for k in ("mean_queue_ns","ready_upper_ns")),
          round(sum(r["bytes"] for r in rows)/sum(values)*1e9/2**30,2))
