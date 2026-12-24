"""Post-run evaluator. No network or inference."""
from collections import Counter,defaultdict
from datetime import datetime
from pathlib import Path
import json,hashlib,random
from statistics import mean
from experiments.web_v3_2.analyze import quality,stats,swap,lines,read

H=Path(__file__).resolve().parent
O=H/'results'
ARMS="ABCD"
cfg=read(H/'config.json')
cases={c['id']:c for c in read(H/'cases.json')}
ids=sorted(cases)
labels={}
history={'C':{},'D':{}}
groups=defaultdict(set)
for panel,source,key in [('V31','web_v3','key'),('V32','web_v3_2','metadata')]:
    folder=H.parent/source
    meta=read(folder/(key+'.json'))
    for c in read(folder/'cases.json'):
        j=str(c['id'])
        i=f"{panel}-{int(j):03}"
        assert c['question']==cases[i]['question']
        labels[i]=read(folder/'oracle.json')[j]
        groups[panel].add(i)
        groups[meta[j]['category']].add(i)
    for k in history:
        for r in lines(H.parent/f"web_v3_{panel[-1]}"/f'results/{k}.jsonl'):
            i=f"{panel}-{r['id']:03}"
            assert r['messages_sha256']==cases[i]['messages_sha256']
            history[k][i]=r
assert Counter(labels.values())=={'LOCAL':64,'SEARCH':56}
samples=lines(H/'resources.jsonl')
sessions=lines(O/'sessions.jsonl')
servers={str(s["server"]) for s in sessions if "server" in s}
runners={str(s["runner"]) for s in sessions if "runner" in s}
rows={}
for a in ARMS:
    raw=lines(O/f"{a}.jsonl")
    rows[a]={r["id"]:r for r in raw}
    assert len(raw)==120 and list(rows[a])==list(cases)
assert [(r["id"],r["arm"]) for r in lines(O/"started.jsonl")]==[
    (i,a) for j,i in enumerate(cases) for a in cfg["order"][j%4]]
for i in ids:
    rs=[rows[a][i] for a in ARMS]
    assert len({r["tokens_sha256"] for r in rs})==1
    assert all(r["messages_sha256"]==cases[i]["messages_sha256"] for r in rs)
    for r in rs:
        if "error" in r:
            continue
        t=r["timings"]
        assert t["cache_n"]==0 and t["prompt_n"]==r["input"]==history["D"][i]["input"]
        r.update(runtime=(t["prompt_ms"]+t["predicted_ms"])/1000,prompt_s=t["prompt_ms"]/1000,
                 decode_s=t["predicted_ms"]/1000,prompt_tps=t["prompt_per_second"])
        r["overhead"]=r["seconds"]-r["runtime"]
        r["client_parse_score"]=sum(r.get(k,0) for k in ["select_s","json_s","score_s"])
        r["unassigned"]=r["overhead"]-r["client_parse_score"]-r.get("body_read_s",0)
        if "tensor" in r:
            z=r["tensor"]
            r["native_ns"]=z["ns"]
            r["direct"]=z["SEARCH"]-z["LOCAL"]
            if r["arm"]=="D":
                assert r["direct"]==r["margin"]
            else:
                assert r["returned"]==248320
                assert abs(r["reported_logp"]["SEARCH"]-r["reported_logp"]["LOCAL"]-r["margin"])<1e-10
            assert abs(sum(r["relative"].values())-1)<1e-12
            assert r["route"]==("SEARCH" if r["margin"]>0 else "LOCAL" if r["margin"]<0 else "INVALID")


def save(name,obj):
    (H/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def resource(sample):
    def peak(pids):
        return max(sum(kib for p,kib in s["rss_kib"].items() if p in pids) for s in sample)/1024**2
    return dict(n=len(sample),runner_GiB=peak(runners),server_GiB=peak(servers),
                combined_GiB=peak(servers|runners),pressure=Counter(s['pressure'] for s in sample),
                swap_MiB=dict(start=swap(sample[0]),end=swap(sample[-1]),peak=max(map(swap,sample)),
                              growth=swap(sample[-1])-swap(sample[0])))


def compare(ref,arm):
    diff=[i for i in ids if ref[i]["route"]!=arm[i]["route"]]
    return dict(agree=len(ids)-len(diff),different=diff,
                gains=[i for i in diff if arm[i]["route"]==labels[i]],
                losses=[i for i in diff if ref[i]["route"]==labels[i]])


def evaluate(a):
    data=rows[a]
    q=quality(data,labels,ids)
    q['groups']={k:dict(n=len(g),correct=sum(data[i]["route"]==labels[i] for i in g)) for k,g in groups.items()}
    q["vs_B"]=compare(rows["B"],data)
    q["historical"]=compare(history["C" if a=="A" else "D"],data)
    q["errors"]={i:r["error"] for i,r in data.items() if "error" in r}
    keys="""seconds runtime prompt_s prompt_tps decode_s ttft decode_tps overhead body_bytes body_read_s
            json_s select_s score_s client_parse_score unassigned server_cpu_s client_cpu_s native_ns input output"""
    q["perf"]={k:stats([r[k] for r in data.values() if r.get(k)!=None]) for k in keys.split()}
    q["resources"]=resource([s for s in samples if s['case'] and s['case'][1]==a])
    return q


def numerical(data,field="margin"):
    base=rows["B"]
    detail={}
    for i in ids:
        if field not in data[i] or "margin" not in base[i]:
            continue
        x,y=base[i]["margin"],data[i][field]
        err=abs(y-x)
        detail[i]=dict(reference=x,value=y,absolute=err,
                       relative=err/abs(x) if abs(x)>=cfg["relative_floor"] else None,
                       same_sign=x*y>0 or x==y==0)
    return dict(n=len(detail),absolute=stats([d["absolute"] for d in detail.values()]),
                relative=stats([d["relative"] for d in detail.values() if d["relative"]!=None]),
                sign_agreement=sum(d["same_sign"] for d in detail.values()),
                exceed=[i for i,d in detail.items() if d["absolute"]>cfg["atol"]],detail=detail)


def paired_cost(base,opt):
    """Exploratory block bootstrap, retain each full rotation of the four orders."""
    rng=random.Random(271828)
    result={}
    for k in ("seconds","runtime","overhead","server_cpu_s","client_cpu_s"):
        diff=[rows[base][i][k]-rows[opt][i][k] for i in cases
              if k in rows[base][i] and k in rows[opt][i]]
        d=stats(diff)
        d["saved"]=sum(v>0 for v in diff)
        if len(diff)==120:
            blocks=[mean(diff[i:i+4]) for i in range(0,120,4)]
            means=sorted(sum(rng.choices(blocks,k=30))/30 for _ in range(10000))
            d["block_interval"]=[means[249],means[9749]]
        result[k]=d
    return result


def summarize():
    numerical_results={a:numerical(rows[a]) for a in "CD"}
    numerical_results["same_tensor_B"]=numerical(rows["B"],"direct")
    numerical_results["historical_D"]=numerical(history["D"])
    numerical_results["smallest"]=sorted(ids,key=lambda i:abs(rows['B'][i].get('margin',float("inf"))))[:5]
    for a in 'CD':
        numerical_results[a]["max_probability_error"]=max(abs(rows[a][i]["relative"][k]-rows['B'][i]["relative"][k])
            for i in ids for k in ('LOCAL','SEARCH') if "relative" in rows[a][i] and "relative" in rows['B'][i])
    save("numerical_equivalence.json",numerical_results)
    arms={a:evaluate(a) for a in ARMS}
    def elapsed(first,last):
        times=lambda key:[datetime.fromisoformat(s[key]) for s in sessions if key in s]
        return (times(last)[-1]-times(first)[0]).total_seconds()
    metrics=dict(arms=arms,resources=resource(samples),wall=elapsed("start","end"),
                 paired={p:paired_cost(*p) for p in ("BC","BD","CD","AD")},
                 startup=elapsed("start","ready"),panel=elapsed("panel","completed"),
                 restarts=len(servers)-1,cooldowns=sum("cooldown" in s for s in sessions),
                 thermal=Counter(s['therm'] for s in sessions if "therm" in s),
                 freeze=hashlib.sha256((H/"freeze.sha256").read_bytes()).hexdigest())
    assert metrics["freeze"]==sessions[0]["freeze"]
    save("metrics.json",metrics)
    return arms,numerical_results,metrics["paired"]


def tables(arms,num,paired):
    text=["# Raven V3.3 · Tabel audit","", "## Hasil utama",""]
    def line(*cells):
        text.append("| "+" | ".join(str(c) for c in cells)+" |")
    def header(*cells):
        text.append("")
        line(*cells)
        line(*["---"]*len(cells))
    def main(label,fn):
        line(label,*(fn(arms[a]) for a in ARMS))
    def pct(x):
        return f"{x*100:.2f}%"
    def val(a,k,stat="mean"):
        return arms[a]["perf"][k][stat]
    header("Metrik","A Grammar","B Full Scoring","C Optimized API","D Direct Logits")
    main("Benar",lambda x:f"{x['correct']}/120")
    for k,label in [("accuracy","Akurasi"),("balanced","Balanced accuracy"),("macro_f1","Macro F1")]:
        main(label,lambda x:pct(x[k]))
    for cls in ["SEARCH","LOCAL"]:
        for k in ["precision","recall","f1"]:
            main(cls+" "+k,lambda x:pct(x["classes"][cls][k]))
        main(cls+" → LOCAL / SEARCH / invalid",lambda x:" / ".join(map(str,x["matrix"][cls].values())))
    main("Invalid",lambda x:len(x["invalid"]))
    for k,title in [("vs_B","B"),("historical","historis")]:
        main("Sama dengan "+title,lambda x:f"{x[k]['agree']}/120")
        main("Berubah / pulih / regresi vs "+title,
             lambda x:" / ".join(str(len(x[k][v])) for v in ["different","gains","losses"]))
    for k in arms["A"]["groups"]:
        main(k,lambda x:f"{x['groups'][k]['correct']}/{x['groups'][k]['n']}")
    main("Inference",lambda x:x['n'])
    for k in ["input","output","body_bytes","seconds"]:
        main("Total "+k,lambda x:round(x["perf"][k]["total"],3))
    for stat in ("mean","median","p95","min","max"):
        main("Keputusan (s) "+stat,lambda x:f"{x['perf']['seconds'][stat]:.4f}")
    for k in "runtime prompt_s prompt_tps decode_s ttft decode_tps overhead body_bytes body_read_s json_s select_s score_s client_parse_score unassigned client_cpu_s server_cpu_s native_ns".split():
        main("Rerata "+k,lambda x:f"{x['perf'][k]['mean']:.7f}" if x["perf"][k] else "—")
    for k in ("server_GiB","runner_GiB","combined_GiB"):
        main("RSS puncak sampel "+k,lambda x:f"{x['resources'][k]:.3f}")
    for k in ("1","2","4"):
        main("Sampel tekanan "+k,lambda x:x["resources"]["pressure"][k])
    text.extend(["","Waktu dalam detik kecuali native_ns. Tanda — berarti tidak diukur atau tidak berlaku. Waktu C menggabungkan pemindaian dan perhitungan. Body A dihitung dari baris SSE yang dikonsumsi. CPU adalah waktu proses, bukan wall. Rerata runtime mengikuti timer server. unassigned mengurangi waktu baca dan parsing/scoring dari residu. Detail per sesi di metrics.json."])
    for a in "CD":
        text.extend(["",f"## Penghematan B ke {a}"])
        header("Komponen","Baseline","Optimized","Penghematan absolut","Penghematan %")
        for k in "seconds runtime overhead body_bytes body_read_s client_parse_score client_cpu_s server_cpu_s unassigned".split():
            b,v=val("B",k),val(a,k)
            line(k,f"{b:.7f}",f"{v:.7f}",f"{b-v:.7f}",f"{100*(b-v)/b:.5f}%")
    text.extend(["","## Selisih berpasangan eksploratif","","Positif berarti arm kedua lebih hemat. Interval persentil bootstrap 95% dari 10.000 resampling blok empat soal berurutan dengan seed 271828. Setiap blok mempertahankan satu rotasi utuh. Ini analisis tambahan pasca-freeze. Ketergantungan waktu antarblok dapat mempersempit interval secara semu."])
    header("Pasangan","Komponen","Hemat pada n soal","Rerata s","Median s","Interval rerata s")
    for pair,components in paired.items():
        for k,d in components.items():
            line(pair,k,d["saved"],f"{d['mean']:.5f}",f"{d['median']:.5f}",
                 " … ".join(f"{x:.5f}" for x in d.get("block_interval",[])))
    text.extend(["","## Ekuivalensi numerik","","Galat absolut dalam nat. Perbandingan historis menggunakan skor D lama."])
    header("Acuan B vs","n","Tanda sama","Median","p95","Maksimum","Melebihi toleransi")
    for k in ("same_tensor_B","C","D","historical_D"):
        n=num[k]
        line(k,n["n"],n["sign_agreement"],*(f"{n['absolute'][s]:.8g}" for s in ("median","p95","max")),len(n["exceed"]))
    text.extend(["","## Margin B terkecil"])
    header("ID","Margin B","Peringkat LOCAL / SEARCH","P relatif SEARCH")
    for i in num["smallest"]:
        b=rows["B"][i]
        line(i,b["margin"],f"{b['rank']['LOCAL']} / {b['rank']['SEARCH']}",b["relative"]["SEARCH"])
    def diagnosis(i):
        v={a:rows[a][i]["route"] for a in ARMS}
        reasons=[]
        if any("error" in rows[a][i] for a in ARMS):
            reasons.append("Teknis, lihat log")
        if v["A"]!=v["B"]:
            reasons.append("Grammar berbeda, potongan SSE "+repr(rows["A"][i].get("chunks")))
        if len({v[a] for a in "BCD"})>1:
            reasons.append("Skor berbeda keputusan")
        for a in "CD":
            if i in num[a]["exceed"]:
                reasons.append(a+" di luar toleransi")
        bad="".join(a for a in ARMS if v[a]!=labels[i])
        if bad:
            reasons.append(bad+(" melewatkan pencarian" if labels[i]=="SEARCH" else " mencari tanpa perlu"))
        return ". ".join(reasons) or "—"
    for failures,title in [(True,"Perbedaan dan kesalahan bersama"),(False,"Seluruh 120 pertanyaan")]:
        text.extend(["","## "+title,"","Latensi per soal dalam detik sesuai urutan A/B/C/D. Δ adalah margin arm dikurangi B. Potongan SSE tidak membuktikan ID token."])
        header("ID","Pertanyaan","Expected","A","B","C","D","Margin B","Margin C","Margin D","Δ C","Δ D","Latensi A/B/C/D","Diagnosis")
        for i in ids:
            diag=diagnosis(i)
            if failures and diag=="—":
                continue
            r=[rows[a][i] for a in ARMS]
            margins=[x.get("margin",float("nan")) for x in r[1:]]
            line(i,cases[i]["question"].replace("|","\\|").replace("\n","<br>"),labels[i],
                 *(x["route"] for x in r),*(f"{v:.9f}" for v in margins),
                 *(f"{v-margins[0]:.4g}" for v in margins[1:]),
                 " / ".join(f"{x['seconds']:.3f}" if x.get("seconds") else "—" for x in r),diag)
    (H/"tables.md").write_text("\n".join(text)+"\n")


if __name__=="__main__":
    tables(*summarize())
