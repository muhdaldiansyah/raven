"""Exploratory sensitivity analysis, after observing the primary replay."""
import json
from routing import traces, sizes, MIB


def replay(steps, depth, budget, order):
    weights = sizes[:depth]
    slots = min(8, budget*MIB//sum(weights))
    keysets = [set() for _ in weights]
    miss = 0
    for step in steps:
        for l, size in enumerate(weights):
            ids = step[l]
            miss += size*len(set(ids)-keysets[l])
            keysets[l] = set(ids[:slots] if order=="leading" else ids[-slots:] if slots else ())
    return dict(depth=depth,budget=budget,resident_mib=256*sum(sizes[depth:])/MIB,
                slots=slots,cache_mib=slots*sum(weights)/MIB,order=order,
                miss_mib_step=miss/MIB/len(steps),hit=1-miss/(8*len(steps)*sum(weights)))


out = []
for i,p in enumerate(traces("raw/route.csv")):
    for depth in (20,26,40):
        for mb in (0,64,128,256):
            for order in ("leading","trailing"):
                out.append(dict(prompt=i,**replay(p,depth,mb,order)))
print(json.dumps(out,indent=2))
