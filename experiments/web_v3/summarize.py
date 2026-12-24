"""Aggregate the recorded panel with manual, case-level adjudication (no inference)."""
import json
import math
import statistics as st
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT/"results"
arms = "ABC"


def records(name):
    return list(map(json.loads,(OUT/(name+".jsonl")).read_text().splitlines()))


def fmt(x):
    return f"{x:.2f}"


def p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1]


def rate(count, n):
    return f"{count}/{n} ({count/n:.2%})" if n else "—"


def table(head, rows):
    def line(cells):
        return "| " + " | ".join(str(x).replace("|","\\|").replace("\n"," ") for x in cells) + " |"
    return "\n".join([line(head),line(["---"]*len(head)),*map(line,rows)])+"\n"


cases = json.loads((ROOT/"cases.json").read_text())
keys = {int(k):v for k,v in json.loads((ROOT/"key.json").read_text()).items()}
rows = {a:{r["id"]:r for r in records(a)} for a in arms}
resources = records("resources")
sessions = records("sessions")
server = str(sessions[1]["server"])
parent = str(sessions[0]["pid"])
assert len(records("started"))==120 and all(len(records(a))==len(rows[a])==40 for a in arms)
assert all(not rows[a][c["id"]]["http"] for a in arms for c in cases if not c["public"])
assert all(len(r["http"])<=3 and all(h["terms"] in r["plan"] for h in r["http"])
           for a in arms for r in rows[a].values())
grades = {int(k):v for k,v in json.loads((ROOT/"grades.json").read_text()).items()}
assert keys.keys()==grades.keys()
ids = set(keys)
correct = {a:{i for i in ids if grades[i]["score"][j]=="1"} for j,a in enumerate(arms)}
target = {i for i in ids if keys[i]["expected"]=="SEARCH"}
clean = {i for i in ids if all(not rows[a][i].get("error") for a in arms)}
cat = {g:{i for i in ids if keys[i]["category"]==g} for g in ("Terkini","Resmi","Stabil","Nalar","Input")}
metrics = {}
def metric(label,value):
    metrics.setdefault(label,[]).append(value)


def compare(a):
    data=list(rows[a].values())
    good=correct[a]
    valid={i for i in ids if rows[a][i]["route"]==keys[i]["expected"]}
    searches={i for i in ids if rows[a][i]["route"]=="SEARCH"}
    tp=len(target & searches)
    calls=[m for r in data for m in r["model"]]
    http=[h for r in data for h in r["http"]]
    latency=[r["seconds"] for r in data]
    ttft=[r["model"][0]["ttft"] for r in data]
    samples=[r for r in resources if r["case"] and r["case"][1]==a]
    metric("Jawaban benar",rate(len(good),40))
    metric("Panel bebas error teknis",rate(len(good & clean),len(clean)))
    metric("Rute sesuai",rate(len(valid),40))
    metric("Presisi SEARCH",rate(tp,len(searches)))
    metric("Recall SEARCH",rate(tp,16))
    metric("F1 SEARCH",f"{2*tp/(16+len(searches)):.1%}")
    metric("FP / FN eksplisit / invalid",f"{len(searches-target)} / {sum(rows[a][i]['route']=='LOCAL' for i in target)} / {sum(r['route']=='INVALID' for r in data)}")
    metric("Benar dengan rute salah",sorted(good-valid))
    metric("Salah dengan rute benar",sorted(valid-good))
    metric("Pulih dari A",sorted(good-correct['A']))
    metric("Regresi dari A",sorted(correct['A']-good))
    metric("Benar pada 24 soal lokal",rate(len(good-target),24))
    metric("Benar pada 16 soal web",rate(len(good & target),16))
    metric("Kutipan cocok / SEARCH",rate(sum(bool(r.get("matched")) for r in data),len(searches)))
    metric("Bukti mendukung kunci / SEARCH",rate(sum(a in g["support"] for g in grades.values()),len(searches)))
    metric("Penerbit diminta / 8 resmi",rate(sum(a in grades[i]["source"] for i in cat["Resmi"]),8))
    metric("HTTPS 200 / semua respons HTTP",f"{sum(h.get('status')==200 for h in http)} / {sum('status' in h for h in http)}")
    metric("HTTP error / retry / gagal pra-HTTP",f"{sum(h.get('status',200)>=400 for h in http)} / {sum(h['retry']>0 for h in http)} / {sum('status' not in h for h in http)}")
    metric("Inference total / rata-rata per soal",f"{len(calls)} / {len(calls)/40:.3f}")
    metric("Token masukan / keluaran"," / ".join(str(sum(m[f] for m in calls)) for f in ("input","output")))
    metric("TTFT median / p95 (detik)",f"{fmt(st.median(ttft))} / {fmt(p95(ttft))}")
    metric("Decode median (token/detik)",fmt(st.median(m["tps"] for m in calls if m["tps"])))
    metric("Latensi median / rata-rata / p95 (detik)"," / ".join(map(fmt,[st.median(latency),st.mean(latency),p95(latency)])))
    metric("Total durasi kasus (detik)",fmt(sum(latency)))
    metric("Puncak RSS server (GiB)",fmt(max(r["rss_kib"].get(server,0) for r in samples)/2**20))
    metric("Puncak RSS runner + server (GiB)",fmt(max(sum(r["rss_kib"].get(p,0) for p in [parent,server]) for r in samples)/2**20))
    metric("Pressure sistem (kode)",", ".join(sorted(set(r["pressure"] for r in samples))))
    return valid


routes={a:compare(a) for a in arms}
print(table(["Metrik","Local Only","Oracle Routing","Autonomous Routing"],[[k,*v] for k,v in metrics.items()]))
print("## Akurasi per kategori\n")
print(table(["Kategori","A benar","B benar","C benar","C rute benar"],[[g,*[rate(len(correct[a]&group),8) for a in arms],rate(len(routes["C"]&group),8)] for g,group in cat.items()]))
print("## Matriks keputusan C\n")
print(table(["Ekspektasi C","LOCAL","SEARCH","INVALID"],[[k,*[sum(rows['C'][i]['route']==v for i in group) for v in ('LOCAL','SEARCH','INVALID')]] for k,group in [('LOCAL',ids-target),('SEARCH',target)]]))
print("## Hasil tiap soal\n")
print("A selalu LOCAL. B mengikuti kolom harapan. Angka 1 berarti benar, 0 gagal. Rincian jawaban mentah tersedia di JSONL.\n")
print(table(["ID","Pertanyaan","Harapan","Rute C","A","B","C","Kunci","Bukti dan diagnosis"],[
    [i,c["question"],keys[i]["expected"],rows["C"][i]["route"],*grades[i]["score"],keys[i]["answer"],grades[i]["note"] or "—"]
    for c in cases for i in [c["id"]]]))
