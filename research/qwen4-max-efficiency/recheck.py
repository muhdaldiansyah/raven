"""Independent client-side throughput and integrity checks, no server TPS assumption."""

import json, collections, statistics

d = collections.defaultdict(list)
for j in map(json.loads, open("EXPERIMENTS.jsonl")):
    if "events" not in j:
        continue
    e = j["events"]
    t = j["timing"]
    ids = [i for _, v, _ in e for i in (v or [])]
    if not e:
        continue
    assert all(a[0] <= b[0] for a, b in zip(e, e[1:]))
    interval = e[-1][0] - e[0][0]
    d[j["id"]].append(
        dict(
            case=j["case"],
            actual=len(ids),
            reported=t["predicted_n"],
            ids=ids,
            expected=j["data"]["n_predict"],
            prompt=t["prompt_n"],
            sec=interval,
            wall=j["elapsed"],
            rate=(len(ids) - 1) / interval if interval else None,
            ttft=e[0][0],
            draft=t.get("draft_n", 0),
            accepted=t.get("draft_n_accepted", 0),
            decode=t["predicted_ms"] / 1000,
        )
    )


def summary(rows):
    n = sum(r["actual"] - 1 for r in rows)
    duration = sum(r["sec"] for r in rows)
    return dict(
        count=len(rows),
        intervals=n,
        client=n / duration if duration else None,
        wall=sum(r["actual"] for r in rows) / sum(r["wall"] for r in rows),
        server=sum(r["reported"] - 1 for r in rows) / sum(r["decode"] for r in rows)
        if sum(r["decode"] for r in rows)
        else None,
        mismatch=sum(r["actual"] != r["reported"] for r in rows),
        ttft=statistics.median(r["ttft"] for r in rows),
        draft=sum(r["draft"] for r in rows),
        accepted=sum(r["accepted"] for r in rows),
    )


out = {}
for key, rows in d.items():
    out[key] = summary(rows)
    if len(rows) == 6:
        out[key].update(early=summary(rows[:3]), late=summary(rows[3:]))
    if len(rows) == 2:
        out[key].update(warm=summary(rows[1:]), same=rows[0]["ids"] == rows[1]["ids"])
    print(key, *(round(v, 3) if type(v) == float else v for v in list(out[key].values())[:9]))
json.dump(out, open("reports/client.json", "w"), indent=2)
