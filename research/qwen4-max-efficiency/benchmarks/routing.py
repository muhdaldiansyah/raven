"""Trace-only replay of b13368 routed experts. No SSD traffic inferred."""
import csv
import hashlib
import json
import sys
import time
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path
from ranges import spans

MIB = 1 << 20
sizes = [sum(length for _, length in m) for m in spans()]
assert sum(sizes)*8 == 281.25*MIB


def traces(path):
    prompts = []
    with open(path) as f:
        for name, n, pos, *raw in csv.reader(f):
            if not name.startswith("ffn_moe_topk-"):
                continue
            layer = int(name.rsplit("-",1)[1])
            if int(n) > 1:
                if layer == 0 and pos == '0' and (not prompts or prompts[-1]):
                    prompts.append([])
                continue
            if not prompts[-1] and layer == 39:  # prefill only computes logits for its final token
                continue
            assert prompts and pos == '0'
            if layer == 0:
                prompts[-1].append([])
            step = prompts[-1][-1]
            ids = tuple(map(int,raw))
            assert layer == len(step) and len(set(ids)) == len(ids) == 8 and min(ids)>=0 and max(ids)<256
            step.append(ids)
    assert len(prompts) >= 3 and all(len(p)>1 for p in prompts)
    assert all(len(s)==40 for p in prompts for s in p)
    return prompts


def demands(prompt):
    for step in prompt:
        for layer, ids in enumerate(step):
            yield layer, ids


def lru(prompt, budget):
    cache = OrderedDict()
    used = 0
    for layer, ids in demands(prompt):
        hits = {i for i in ids if (layer,i) in cache}
        yield hits, cache
        for i in ids:
            key = (layer,i)
            if key in cache:
                cache.move_to_end(key)
            else:
                cache[key] = sizes[layer]
                used += sizes[layer]
        while used > budget:
            used -= cache.popitem(last=False)[1]


def local(prompt, slots, policy):
    # Bypass allowed. All hits of a layer are consumed before admitting misses.
    future = defaultdict(list)
    if policy == "min":
        for t in reversed(range(len(prompt))):
            for layer, ids in enumerate(prompt[t]):
                for i in ids:
                    future[layer,i].append(t)
    cache = [OrderedDict() for _ in sizes]
    freq = [Counter() for _ in sizes]
    for t, step in enumerate(prompt):
        for layer, ids in enumerate(step):
            c = cache[layer]
            yield c.keys() & set(ids), c
            for i in ids:
                if policy == "min":
                    remaining = future[layer,i]
                    assert remaining.pop()==t
                    c[i] = -remaining[-1] if remaining else -len(prompt)
                elif policy == "lfu":
                    freq[layer][i] += 1
                    c[i] = freq[layer][i]
                else:
                    c[i] = t
                c.move_to_end(i)
            while len(c)>slots:
                c.pop(min(c,key=c.get))


def summarize(prompt, replay):
    h = b = 0
    for (layer, ids),(hits,_) in zip(demands(prompt), replay, strict=True):
        h += len(hits)
        b += sizes[layer]*len(hits)
    need = sum(sizes)*8*len(prompt)
    return dict(hits=h, hit_fraction=h/(320*len(prompt)), byte_fraction=b/need,
                miss_mib_step=(need-b)/MIB/len(prompt), bytes_missed=need-b)


def cache_summary(prompt):
    result = {f"lru_{mb}":summarize(prompt,lru(prompt,mb*MIB))
              for mb in (0,128,256,288,512,1024,2048,4096,9000)}
    unique = sum(sizes[l] for l, i in {(l,i) for l,ids in demands(prompt) for i in ids})
    assert result["lru_9000"]["bytes_missed"] == unique
    for policy in ("lru", "lfu", "min"):
        for slots in (4,7,8,14,29,58):
            result[f"{policy}_slots_{slots}"] = summarize(prompt,local(prompt,slots,policy))
    return result


def train(prompt):
    profile = defaultdict(Counter)
    for t, step in enumerate(prompt):
        for l,ids in enumerate(step):
            profile["freq",l].update(ids)
            if t:
                for i in prompt[t-1][l]:
                    profile["token",l,i].update(ids)
            if l:
                for i in step[l-1]:
                    profile["layer",l,i].update(ids)
    return profile


def predict(profile, name, l, previous, lower, recent):
    if name == "none": return []
    if name == "previous": return previous
    if name == "freq": score = profile["freq",l]
    if name == "recent": score = recent[l]
    if name in ("token","layer"):
        score = Counter()
        for i in (previous if name=="token" else lower):
            score.update(profile.get((name,l,i),{}))
    if name == "recur":
        score = Counter({i:v for i,v in recent[l].items() if v>=2})
    return [i for i,_ in score.most_common(8)]


def evaluate(prompt, profile, mb):
    totals = defaultdict(Counter)
    calls = Counter()
    runtime = Counter()
    recent = [Counter() for _ in sizes]
    state = lru(prompt,mb*MIB)
    for t,step in enumerate(prompt):
        for l,ids in enumerate(step):
            hits,cache = next(state)
            previous = prompt[t-1][l] if t else ()
            lower = step[l-1] if l else ()
            predictions = {"oracle":ids}
            for name in ("none","previous","freq","recent","recur","token","layer"):
                start = time.perf_counter_ns()
                predictions[name] = predict(profile,name,l,previous,lower,recent)
                runtime[name] += time.perf_counter_ns()-start
                calls[name] += 1
            missing = set(ids)-hits
            for name,ranked in predictions.items():
                for k in (2,4,8):
                    prefetch = {i for i in ranked[:k] if (l,i) not in cache}
                    useful = len(prefetch & missing)
                    counter = totals[f"{name}_{k}"]
                    counter.update(dict(top=len(set(ranked[:k]) & set(ids)),
                                        predicted=len(ranked[:k]), issued=len(prefetch),
                                        covered=int(bool(prefetch)), useful=useful,
                                        useful_bytes=useful*sizes[l],
                                        wasted_bytes=(len(prefetch)-useful)*sizes[l],
                                        miss=len(missing),miss_bytes=len(missing)*sizes[l]))
            recent[l].update(ids)
            if t>=3:
                recent[l].subtract(prompt[t-3][l])
                recent[l] += Counter()
    for key,stats in totals.items():
        name = key.split("_")[0]
        dict.update(stats,dict(raw_recall=stats["top"]/(320*len(prompt)),
                          raw_precision=stats["top"]/(stats["predicted"] or 1),
                          precision=stats["useful"]/(stats["issued"] or 1),
                          miss_recall=stats["useful"]/stats["miss"],
                          byte_recall=stats["useful_bytes"]/stats["miss_bytes"],
                          coverage=stats["covered"]/(40*len(prompt)),
                          score=stats["useful_bytes"]-stats["wasted_bytes"],
                          ranking_ns_layer=runtime[name]/calls[name] if calls[name] else None))
    assert totals["oracle_8"]["byte_recall"] == 1 and totals["none_8"]["score"] == 0
    return totals


if __name__=="__main__":
    path = Path(sys.argv[1])
    trainset,dev,*heldout = traces(path)
    profile = train(trainset)
    tuning = evaluate(dev,profile,512)
    best = max((k for k in tuning if not k.startswith("oracle")),key=lambda k:tuning[k]["score"])
    result = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  sizes=sizes,training=len(trainset),dev=len(dev),tuning=tuning,best=best,test=[])
    for prompt in heldout:
        cache = cache_summary(prompt)
        forecasts = {mb:evaluate(prompt,profile,mb) for mb in (0,512)}
        for mb in forecasts:
            assert forecasts[mb]["none_2"]["miss_bytes"] == cache[f"lru_{mb}"]["bytes_missed"]
        result["test"].append(dict(n=len(prompt),cache=cache,forecasts=forecasts))
    print(json.dumps(result,indent=2))
