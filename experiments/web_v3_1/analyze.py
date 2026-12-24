"""Read-only with respect to raw observations. No runtime or network imports."""
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean, median

HERE=Path(__file__).resolve().parent
ROOT=HERE/"results"
OLD=HERE.parent/"web_v3"
ARMS='ABCD'
IDS=range(1,41)
LABELS=['LOCAL','SEARCH','INVALID']


def read(p):
    return json.loads(p.read_text())


def lines(p):
    return list(map(json.loads,p.read_text().splitlines()))


def save(name,data):
    (HERE/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n")


def ratio(a,b):
    return a/b if b else None


def stats(x):
    x=sorted(x)
    if not x:
        return None
    return dict(n=len(x),min=x[0],median=median(x),mean=mean(x),p95=x[math.ceil(.95*len(x))-1],max=x[-1],total=sum(x))


def wilson(h,n):
    z=1.95996398454
    half=z*math.sqrt(h*(n-h)/n+z*z/4)
    return [(h+z*z/2+s*half)/(n+z*z) for s in (-1,1)]


def mcnemar(loss,gain):
    n=loss+gain
    return min(1,2*sum(math.comb(n,i) for i in range(min(loss,gain)+1))/2**n)


def swap(r):
    return float(r['swap'].split('used = ')[1].split('M')[0])


def resources(samples):
    return dict(n=len(samples),server_peak_GiB=max(r["rss_kib"].get(server,0) for r in samples)/2**20,
                runner_peak_GiB=max(r["rss_kib"][runner] for r in samples)/2**20,
                combined_peak_GiB=max(sum(r['rss_kib'].values()) for r in samples)/2**20,
                pressure=Counter(r["pressure"] for r in samples),
                swap_MiB=dict(start=swap(samples[0]),end=swap(samples[-1]),
                              growth=swap(samples[-1])-swap(samples[0]),peak=max(map(swap,samples))))


def summarize(arm):
    rec=rows[arm]
    matrix={x:{y:sum(truth[i]==x and rec[i]["route"]==y for i in IDS) for y in LABELS} for x in LABELS[:2]}
    classes={}
    for label in LABELS[:2]:
        t=matrix[label][label]
        pred=sum(m[label] for m in matrix.values())
        actual=sum(matrix[label].values())
        classes[label]=dict(precision=ratio(t,pred),recall=t/actual,f1=2*t/(pred+actual))
    right=len(correct[arm])
    valid=40-len(invalid[arm])
    vals=list(rec.values())
    def stat(k):
        return stats([r[k] for r in vals if r.get(k) is not None])
    times=stat("seconds")
    return dict(correct=right,accuracy=right/40,wilson95=wilson(right,40),valid=valid,
                valid_rate=valid/40,invalid_rate=(40-valid)/40,conditional=ratio(right,valid),
                confusion=matrix,classes=classes,balanced=mean(m["recall"] for m in classes.values()),
                categories={k:len(correct[arm]&s)/len(s) for k,s in categories.items()},
                invalid=sorted(invalid[arm]),wrong_valid=sorted(set(IDS)-correct[arm]-invalid[arm]),
                technical={r["id"]:r["error"] for r in vals if "error" in r},
                length=[r["id"] for r in vals if r.get("finish")=="length"],
                requests=len(vals),forward_passes=None,
                input_tokens=sum(r.get("input",0) for r in vals),output_tokens=sum(r.get("output",0) for r in vals),
                candidate_positions=40 if arm=="D" else 0,candidate_scores=2*sum("margin" in r for r in vals),
                ttft=stat("ttft"),decode_tps=stat("decode_tps"),decision=times,total=times,
                valid_prefix=stats([r["prefix"] for r in vals if r.get("prefix") and r["route"]!="INVALID"]),
                resources=resources([r for r in samples if r["case"] and r["case"][1]==arm]))


def state(a,i):
    return 'correct' if i in correct[a] else 'invalid' if i in invalid[a] else 'wrong'


def pair(x,y):
    grid={a+"_"+b:[i for i in IDS if state(x,i)==a and state(y,i)==b]
          for a in ("correct","wrong","invalid") for b in ("correct","wrong","invalid")}
    losses=sorted(correct[x]-correct[y])
    gains=sorted(correct[y]-correct[x])
    return dict(grid=grid,correct_to_failure=losses,failure_to_correct=gains,
                both_failed=sorted(set(IDS)-correct[x]-correct[y]),
                changed_valid=[i for i in IDS if i not in invalid[x]|invalid[y] and rows[x][i]["route"]!=rows[y][i]["route"]],
                accuracy_delta_pp=2.5*(len(gains)-len(losses)),exact_p=mcnemar(len(losses),len(gains)),
                latency_delta=stats([rows[y][i]["seconds"]-rows[x][i]["seconds"] for i in IDS]),
                cost_delta={k:metrics[y][k]-metrics[x][k] for k in ("input_tokens","output_tokens","requests")})


def scores():
    d={i:r for i,r in rows["D"].items() if "margin" in r}
    bins={}
    for label,lo,hi in [("<1",0,1),("1-3",1,3),(">=3",3,math.inf)]:
        subset={i for i,r in d.items() if lo<=abs(r["margin"])<hi}
        bins[label]=dict(n=len(subset),correct=len(subset&correct["D"]),errors=sorted(subset-correct["D"]))
    return dict(bins=bins,absolute_margin={s:stats([abs(r["margin"]) for i,r in d.items() if state("D",i)==s])
                                          for s in ("correct","wrong")},
                max_rank=max(max(r['rank'].values()) for r in d.values()),
                reported_mass=stats([r["mass"] for r in d.values()]),
                cache=Counter(r['cached'] for r in d.values()))


truth={int(i):v for i,v in read(OLD/"oracle.json").items()}
cases=read(OLD/"cases.json")
key=read(OLD/"key.json")
categories={g:{int(i) for i,k in key.items() if k["category"]==g} for g in ("Terkini","Resmi","Stabil","Nalar","Input")}
hist={r["id"]:r for r in lines(OLD/"results/C.jsonl")}
rows={a:{r["id"]:r for r in lines(ROOT/(a+".jsonl"))} for a in ARMS}
samples=lines(ROOT/"resources.jsonl")
first,ready,end=lines(ROOT/"sessions.jsonl")
runner,server=str(first["pid"]),str(ready["server"])
assert all(list(rows[a])==list(IDS) and len(lines(ROOT/(a+".jsonl")))==40 for a in ARMS)
assert all(len({rows[a][i]['messages_sha256'] for a in 'BCD'})==1 for i in IDS)
correct={a:{i for i in IDS if rows[a][i]['route']==truth[i]} for a in ARMS}
invalid={a:{i for i in IDS if rows[a][i]['route']=='INVALID'} for a in ARMS}
metrics={a:summarize(a) for a in ARMS}
paired={p:pair(*p) for p in ("AB","BC","BD","CD")}
old=[i for i in IDS if hist[i]["route"]=="INVALID"]
repro=dict(route_diff=[i for i in IDS if rows["A"][i]["route"]!=hist[i]["route"]],
           text_diff=[i for i in IDS if rows["A"][i].get("text")!=hist[i]["model"][0]["text"]],
           input_tokens_diff=[i for i in IDS if rows["A"][i].get("input")!=hist[i]["model"][0]["input"]],
           subset={a:{s:[i for i in old if state(a,i)==s] for s in ("correct","wrong","invalid")} for a in ARMS})
summary=dict(arms=metrics,paired=paired,scoring=scores(),historical=repro,resources=resources(samples),
             wall=(datetime.fromisoformat(end['end'])-datetime.fromisoformat(first['start'])).total_seconds(),
             local_after_prefix=stats([r["seconds"]-r["prefix"] for r in rows['A'].values()
                                       if r['route']=="LOCAL" and "prefix" in r]))
if __name__=="__main__":
    save("metrics.json",summary)
    save("paired.json",paired)
