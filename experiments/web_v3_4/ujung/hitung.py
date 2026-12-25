import json, sys; from pathlib import Path; from statistics import mean, median
h = Path(__file__).parent; r = [json.loads(l) for l in open(h / "hasil.jsonl")]; a = {}
for x in r: a.setdefault(x["arm"], {})[x["id"]] = x
for k in ("awal", "lanjut", "ikut", "pisah24"):
    v = list(a.get(k, {}).values())
    if not v: continue
    bad = [(x["id"], x["route"]) for x in v if x["route"] != x["expected"]]; s = sorted(x["seconds"] for x in v)
    print(f"{k}: benar {len(v)-len(bad)}/{len(v)} | pencarian terlewat {sum(b[1]=='LOCAL' for b in bad)} | pencarian tak perlu {sum(b[1]=='SEARCH' for b in bad)} | rata {mean(s):.2f} median {median(s):.2f} maks {s[-1]:.2f} dtk | dibaca {mean(x['prompt_n'] for x in v):.0f} | {bad}")
if "awal" in a and "lanjut" in a: print("awal beda dari lanjut:", [i for i in a["awal"] if i in a["lanjut"] and a["awal"][i]["route"] != a["lanjut"][i]["route"]])
T = [t for t in a.get("tanpa", {}) if t in a.get("ujung", {}) and t in a.get("pisah", {})]
tot = {w: [] for w in ("tanpa", "ujung", "pisah")}
for t in sorted(T):
    line = t
    for w in tot:
        x = a[w][t]; d = x["decision"]; tot[w].append(((d["seconds"] if d else 0), x["reply"]["seconds"]))
        line += f" | {w} putus {d['seconds'] if d else 0:.2f} {d['route'] if d else '-'} jawab {x['reply']['seconds']:.2f} (baca {x['reply']['prompt_n']}, simpanan {x['reply']['cache_n']})"
    print(line)
if T:
    base = mean(y for _, y in tot["tanpa"])
    for w in tot: print(w, f"putus {mean(x for x,_ in tot[w]):.2f} mulai jawab {mean(y for _,y in tot[w]):.2f} tambahan {mean(x+y for x,y in tot[w])-base:.2f} dtk")
print("isi sama:", {t: x["same"] for t, x in a.get("isi", {}).items()})
