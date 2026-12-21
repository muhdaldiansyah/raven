"""Print aggregate warm-turn measurements. macOS ru_maxrss is in bytes."""
import json
from math import ceil
from pathlib import Path
from statistics import median
import sys

print("mode n pass median_ms p95_ms first_ms calls in out python_peak_mib cpu_s max_server_mib")
for folder in sys.argv[1:]:
    for name in ("baseline", "off", "metadata", "verbose", "trace", "record"):
        path = Path(folder)/(name+".json")
        if not path.exists():
            continue
        doc = json.loads(path.read_text())
        rows = doc["rows"]
        times = sorted(r["seconds"]*1000 for r in rows)
        calls = [c for r in rows for c in r["calls"]]
        print(name, len(rows), sum(r["passed"] for r in rows),
              round(median(times), 2), round(times[ceil(.95*len(rows))-1], 2),
              round(1000*median(r["ttft"] for r in rows), 2),
              len(calls), sum(c["prompt"] for c in calls), sum(c["tokens"] for c in calls),
              round(doc["rss"]/2**20, 2), round(doc["cpu"], 3),
              round(max(r["server_kib"] for r in rows)/1024, 2))
