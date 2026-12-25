import json
from itertools import takewhile
from pathlib import Path
from quality import cases

rows = {}
for j in map(json.loads, open("EXPERIMENTS.jsonl")):
    if "events" in j:
        rows[j["id"], j["case"]] = j


def ids(j):
    return [v for e in j["events"] for v in e[1]]


def compare(a, b):
    out = []
    for (name, key), r in rows.items():
        if name != a or (b, key) not in rows:
            continue
        s = rows[b, key]
        assert r["data"] == s["data"] and r["timing"]["prompt_n"] == s["timing"]["prompt_n"]
        x, y = ids(r), ids(s)
        paired = list(zip(x, y))
        rec = dict(
            case=key,
            reference=len(x),
            test=len(y),
            matched=sum(i == j for i, j in paired),
            prefix=len(list(takewhile(lambda p: p[0] == p[1], paired))),
            equal=x == y,
        )
        if key in cases:
            rec["passes"] = [cases[key][1]("".join(e[2] for e in j["events"]).strip()) for j in (r, s)]
        out.append(rec)
    return out


pairs = "a1-a2 a1-b a1-mt1 a1-mt2 a1-mt3 a1-mt4 a1-s16 a1-s16m a1-latest a1-df a1-nm a1-comb a1-eco a1-adapt qa-qb qa-qc la-lb la-lc lf-le lf-ld la-lf lb-le lc-ld qa-qd lqa-lg lqb-lh lqa-lqb lg-lh pp1-pp2 pp3-pp4 a1-u1 a1-u2 a1-u3 a1-u4 ctrlm-timed timed-ctrlm2 lqa-kvisolate kvisolate-lg".split()
res = {pair: compare(*pair.split("-")) for pair in pairs}
for k, v in res.items():
    if v:
        print(
            k,
            len(v),
            sum(x["equal"] for x in v),
            sum(x["matched"] for x in v),
            sum(x["reference"] for x in v),
        )
Path("reports/agreement.json").write_text(json.dumps(res, indent=1))
