"""Replay b13368 GET_ROWS in observed order. Never prefetch the table."""

from collections import OrderedDict
from bench import model, sample, guard
import csv, mmap, os, json, time

shard = json.load(open("environment/gguf.json"))[1]
assert shard["tensors"]["per_layer_token_embd.weight"] == [[128, 160003584], 20, 0]
assert mmap.PAGESIZE == 16384
batches = [list(map(int, r[3:])) for r in csv.reader(open("raw/route.csv")) if r[0] == "ple"]
assert len(batches.pop(0)) == 32
rows = [r for b in batches for r in b]
assert all(0 <= r < 160003584 for r in rows)


def offset(i):
    return shard["start"] + 72 * i


def describe(rows):
    pages = [x for r in rows for x in range(offset(r) // 16384, (offset(r) + 71) // 16384 + 1)]
    return dict(
        requests=len(rows),
        distinct=len(set(rows)),
        pages=len(set(pages)),
        cross=len(pages) - len(rows),
        logical=len(rows) * 72,
        unique_page_span=16384 * len(set(pages)),
    )


base = sample(os.getpid())
result = dict(
    start=base,
    all=describe(rows),
    prompt=describe([r for b in batches if len(b) > 16 for r in b]),
    decode=describe([r for b in batches if len(b) == 16 for r in b]),
    runs=[],
)
with open(model.files[1], "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
    for k in [0, 32, 32, 0, 0, 32]:
        guard(sample(), base)
        cache = OrderedDict()
        hits = 0
        t = time.perf_counter_ns()
        out = []
        for i in rows:
            if k and i in cache:
                cache.move_to_end(i)
                hits += 1
                value = cache[i]
            else:
                value = mm[offset(i) : offset(i) + 72]
                if k:
                    cache[i] = value
                    if len(cache) * 72 > k * 2**20:
                        cache.popitem(last=False)
            out.append(value)
        elapsed = time.perf_counter_ns() - t
        result["runs"].append(dict(mib=k, ns=elapsed, hits=hits, sample=sample(os.getpid())))
        if len(result["runs"]) == 1:
            ref = [os.pread(f.fileno(), 72, offset(i)) for i in rows]
        assert out == ref and all(len(v) == 72 for v in out)
print(json.dumps(result, indent=1))
