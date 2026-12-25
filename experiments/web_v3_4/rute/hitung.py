import json, random, statistics as st
from pathlib import Path
R = Path(__file__).resolve().parents[2]; H = Path(__file__).parent
rows = [json.loads(l) for l in open(H/"rows.jsonl")]; by = {}
for r in rows: assert r["id"] not in by.setdefault(r["arm"], {}); by[r["arm"]][r["id"]] = r
B = {r["id"]: r["route"] for r in map(json.loads, open(R/"web_v3_3/results/B.jsonl"))}
D = [r["seconds"] for r in map(json.loads, open(R/"web_v3_3/results/D.jsonl"))]
gold = {}
for v in ("web_v3", "web_v3_2"):
    o = json.loads((R/v/"oracle.json").read_text()); print(v, "oracle:", type(o).__name__, str(o)[:160])
p95 = lambda x: sorted(x)[int(.95*len(x)+.999)-1]
for a, d in by.items():
    s = [r["seconds"] for r in d.values()]
    print(f"{a:4} n={len(s)} rata {st.mean(s):.3f} median {st.median(s):.3f} p95 {p95(s):.3f} maks {max(s):.3f} | token dibaca {st.mean(r['prompt_n'] for r in d.values()):.0f}, dari simpanan {st.mean(r['cache_n'] for r in d.values()):.0f}, tanpa simpanan {sum(r['cache_n']==0 for r in d.values())} soal | beda dari B lama: {[i for i,r in d.items() if r['route']!=B[i]]}")
print(f"D lama rata {st.mean(D):.3f}")
if {"off","on"} <= by.keys():
    ids = sorted(by["off"].keys() & by["on"].keys()); diff = [by["off"][i]["seconds"]-by["on"][i]["seconds"] for i in ids]
    print("beda keputusan off/on:", [i for i in ids if by["off"][i]["route"]!=by["on"][i]["route"]], f"| hemat rata {st.mean(diff):.3f} dtk = {100*st.mean(diff)/st.mean(by['off'][i]['seconds'] for i in ids):.1f}% | on lebih cepat {sum(x>0 for x in diff)}/{len(diff)}")
    random.seed(1); bs = sorted(st.mean(random.choices(diff, k=len(diff))) for _ in range(4000)); print(f"rentang 95% hemat {bs[100]:.2f}-{bs[3900]:.2f} dtk")
