"""Frozen with uji.py: the split, the cut-off rule, and the pass marks are described there."""
import json; from pathlib import Path
r = [json.loads(l) for l in open(Path(__file__).parent / "hasil.jsonl")]; a = {}
for x in r: a.setdefault(x["arm"], {})[x["id"]] = x
order = [c["id"] for c in json.loads((Path(__file__).resolve().parents[2] / "web_v3_3/cases.json").read_text())]
half = [order[::2], order[1::2]]
def score(rows, cut):
    bad = [(x["id"], "terlewat" if x["expected"] == "SEARCH" else "tak perlu") for x in rows if (x["lean"] > cut) != (x["expected"] == "SEARCH")]
    return len(rows) - len(bad), sum(b[1] == "terlewat" for b in bad), bad
def choose(w, ids):
    rows = [a[f"{w}-{k}"][i] for k in ("awal", "lanjut") for i in ids]; v = sorted({x["lean"] for x in rows})
    cuts = [0.0] + [round((p + q) / 2, 4) for p, q in zip(v, v[1:])]
    return max(cuts, key=lambda c: (score(rows, c)[0], -score(rows, c)[1], -abs(c)))
for w in ("baru", "lama"):
    if any(len(a.get(f"{w}-{k}", {})) != n for k, n in (("awal", 120), ("lanjut", 120), ("ikut", 24))): print(w, "belum lengkap", {k: len(v) for k, v in a.items() if k.startswith(w)}); continue
    cut = [choose(w, half[1]), choose(w, half[0])]; semua = choose(w, order); lolos = []      # half 0 is judged with the cut-off from half 1
    for k in ("awal", "lanjut"):
        t = a[f"{w}-{k}"]; z = score(list(t.values()), 0); s = [score([t[i] for i in half[h]], cut[h]) for h in (0, 1)]; b, m = s[0][0] + s[1][0], s[0][1] + s[1][1]
        lolos.append(b >= 115 and m <= 3); print(f"{w}-{k}: batas 0 -> benar {z[0]}/120, terlewat {z[1]} | batas digeser -> benar {b}/120, terlewat {m} {'LULUS' if lolos[-1] else 'GAGAL'} | salah: {s[0][2] + s[1][2]}")
    t = list(a[f"{w}-ikut"].values()); z, s = score(t, 0), score(t, semua); lolos.append(s[0] >= 22)
    print(f"{w}-ikut: batas 0 -> {z[0]}/24 | batas digeser -> {s[0]}/24 {'LULUS' if lolos[-1] else 'GAGAL'} {s[2]}"); print(f"{w}: batas tiap separuh {cut}, dari semua {semua} | SEMUA SYARAT {'LULUS' if all(lolos) else 'TIDAK LULUS'}")
    d = [x["seconds"] for k in ("awal", "lanjut", "ikut") for x in a[f"{w}-{k}"].values()]; print(f"{w}: waktu keputusan rata {sum(d)/len(d):.2f} maks {max(d):.2f} dtk")
old = {}
for x in map(json.loads, open(Path(__file__).parent.parent / "ujung/hasil.jsonl")): old.setdefault(x["arm"], {})[x["id"]] = x
for k in ("awal", "lanjut", "ikut"):
    n = a.get(f"lama-{k}", {}); print(f"pemeriksaan: lama-{k} sama dengan tes tadi pagi {sum((n[i]['lean'] > 0) == (old[k][i]['route'] == 'SEARCH') for i in n)}/{len(n)}")
