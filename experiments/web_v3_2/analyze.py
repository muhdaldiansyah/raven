"""Post-run evaluation only. Run as module from the repo root."""
from collections import Counter,defaultdict
from datetime import datetime
import json
import math
from pathlib import Path
import random
from statistics import mean
from experiments.web_v3_1.analyze import lines, read, stats, wilson, mcnemar, ratio, swap

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'web_v3_1'
OUT=HERE/'results'
LABELS=['LOCAL','SEARCH']
ARMS='CD'


def save(name,obj):
    (HERE/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n')


def quality(records,labels,group):
    matrix={t:Counter(records[i]["route"] for i in group if labels[i]==t) for t in LABELS}
    classes={}
    for k in LABELS:
        tp=matrix[k][k]
        pred=sum(v[k] for v in matrix.values())
        need=sum(matrix[k].values())
        classes[k]=dict(precision=ratio(tp,pred),recall=ratio(tp,need),f1=ratio(2*tp,need+pred))
    good=[i for i in group if labels[i]==records[i]['route']]
    bad=[i for i in group if records[i]['route']=='INVALID']
    n=len(group)
    return dict(n=n,correct=len(good),accuracy=len(good)/n,ci=wilson(len(good),n),
                valid_rate=1-len(bad)/n,invalid_rate=len(bad)/n,invalid=bad,
                fp=matrix["LOCAL"]["SEARCH"],fn=matrix["SEARCH"]["LOCAL"],
                balanced=mean(c['recall'] for c in classes.values()),macro_f1=mean(c['f1'] for c in classes.values()),
                classes=classes,matrix={k:{l:matrix[k][l] for l in LABELS+["INVALID"]} for k in LABELS})


def resources(s):
    def rss(r,p):
        return r['rss_kib'].get(str(p),0)/2**20
    return dict(n=len(s),runner=max(rss(x,pid) for x in s),server=max(rss(x,server) for x in s),
                combined=max(rss(x,pid)+rss(x,server) for x in s),pressure=Counter(x["pressure"] for x in s),
                swap_start=swap(s[0]),swap_end=swap(s[-1]),growth=swap(s[-1])-swap(s[0]),peak=max(map(swap,s)))


def evaluate(a):
    r=rows[a]
    m=quality(r,oracle,ids)
    m["categories"]={k:dict(n=len(g),correct=len(g&good[a]),accuracy=len(g&good[a])/len(g)) for k,g in categories.items()}
    m["contrast"]=dict(n=len(members),correct=len(members&good[a]),total=len(pairs),
                       both=[p for p,g in pairs.items() if g<=good[a]],
                       partial=[p for p,g in pairs.items() if len(g&good[a])==1],
                       neither=[p for p,g in pairs.items() if not g&good[a]],
                       flips=sum(len({r[i]['route'] for i in g})==2 for g in pairs.values()))
    m['errors']={i:t["error"] for i,t in r.items() if "error" in t}
    m['wrong']=sorted(ids-good[a])
    m['resources']=resources([s for s in samples if s['case'] and s['case'][1]==a])
    m["requests"]=len(r)
    for f in ("input","output","seconds","ttft","decode_tps","body_read_s","json_s","score_s","body_bytes"):
        m[f]=stats([t[f] for t in r.values() if t.get(f)!=None])
    m["tokens"]=Counter(t.get('output') for t in r.values())
    m['trace_ids']=sum('token_ids' in t for t in r.values())
    m['model_s']=stats([(t['timings']['prompt_ms']+t['timings']['predicted_ms'])/1000 for t in r.values() if t.get('timings')])
    m['residual_s']=stats([t['seconds']-(t['timings']['prompt_ms']+t['timings']['predicted_ms'])/1000 for t in r.values() if t.get('timings')])
    m['order']={k:stats([r[i]['seconds'] for i in ids if (i%2==1)==(k=='CD')]) for k in ('CD','DC')}
    return m


def paired():
    c,d=good['C'],good['D']
    w=lambda i:int(i in d)-int(i in c)
    contrasts=[sum(w(i) for i in g) for g in pairs.values()]
    singles=[w(i) for i in sorted(ids-members)]
    rng=random.Random(271828)
    dist=sorted((sum(rng.choices(contrasts,k=len(contrasts)))+sum(rng.choices(singles,k=len(singles))))/80 for _ in range(20000))
    signs=Counter({0:1})
    for x in contrasts+singles:
        next_counts=Counter()
        for y,n in signs.items():
            next_counts[y+x]+=n
            next_counts[y-x]+=n
        signs=next_counts
    delta=len(d)-len(c)
    return dict(both_correct=sorted(c&d),C_only=sorted(c-d),D_only=sorted(d-c),both_failed=sorted(ids-(c|d)),
                disagreements=[i for i in sorted(ids) if rows["C"][i]["route"]!=rows["D"][i]["route"]],
                exact_mcnemar=mcnemar(len(c-d),len(d-c)),delta=delta/80,bootstrap_ci=[dist[499],dist[19499]],
                group_exact_p=sum(n for x,n in signs.items() if abs(x)>=abs(delta))/sum(signs.values()),
                latency_delta=stats([rows["D"][i]["seconds"]-rows["C"][i]["seconds"] for i in ids]),
                group_ids={p:sorted(g) for p,g in pairs.items()})


def probability():
    d={i:t for i,t in rows['D'].items() if 'margin' in t}
    win=lambda t:t['relative'][t['route']]
    rank=lambda t:t['rank'][t['route']]
    def describe(group):
        n=len(group)
        return dict(n=n,correct=len(group&good["D"]),accuracy=ratio(len(group&good["D"]),n),
                    fp=sum(oracle[i]=='LOCAL' for i in group-good['D']),
                    fn=sum(oracle[i]=='SEARCH' for i in group-good['D']),
                    mean_abs=mean(abs(d[i]["margin"]) for i in group) if n else None,
                    signed=mean(d[i]["margin"] for i in group) if n else None,
                    mean_relative=mean(win(d[i]) for i in group) if n else None,wrong=sorted(group-good['D']))
    def groups(fn,cuts):
        return [describe({i for i,t in d.items() if lo<=fn(t)<hi}) for lo,hi in zip(cuts,cuts[1:])]
    rel=groups(win,[.5,.6,.75,.9,.95,1.01])
    return dict(n=len(d),mass=groups(lambda t:t["candidate_mass"],[0,.0001,.01,.1,.5,1.01]),relative=rel,
        brier=mean((t['relative']['SEARCH']-int(oracle[i]=='SEARCH'))**2 for i,t in d.items()),
        ece=sum(r['n']*abs(r["accuracy"]-r["mean_relative"]) for r in rel if r['n'])/len(d),
        topk={k:dict(winner_outside=describe({i for i,t in d.items() if rank(t)>k}),
                      missing_either=sum(max(t['rank'].values())>k for t in d.values())) for k in (10,100,1000,10000)},
        by_rank=groups(rank,[1,11,101,1001,10001,248321]),
        abs_margin={k:stats([abs(t["margin"]) for i,t in d.items() if (i in good['D'])==k]) for k in [True,False]},
        max_win=max(rank(t) for t in d.values()),max_rank=max(max(t['rank'].values()) for t in d.values()))


cases={r['id']:r["question"] for r in read(HERE/"cases.json")}
ids=set(cases)
oracle={int(i):v for i,v in read(HERE/"oracle.json").items()}
meta={int(i):v for i,v in read(HERE/"metadata.json").items()}
pairs=defaultdict(set)
categories={k:set() for k in ["Terkini","Resmi","Stabil","Nalar","Input","Ambigu","Informal","Campuran"]}
for i,t in meta.items():
    categories[t['category']].add(i)
    if t['pair']:
        pairs[t['pair']].add(i)
members=set.union(*pairs.values())
rows={a:{r["id"]:r for r in lines(OUT/(a+'.jsonl'))} for a in ARMS}
assert all(set(rows[a])==ids and len(lines(OUT/(a+'.jsonl')))==80 for a in ARMS)
good={a:{i for i in ids if rows[a][i]['route']==oracle[i]} for a in ARMS}
sessions=lines(OUT/"sessions.jsonl")
pid,server=sessions[0]['pid'],sessions[1]['server']
samples=lines(HERE/'resources.jsonl')
dur=lambda a,b:(datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds()
dev_truth={int(i):v for i,v in read(OLD.parent/'web_v3/oracle.json').items()}
dev={a:quality({r['id']:r for r in lines(OLD/"results"/(a+'.jsonl'))},dev_truth,set(dev_truth)) for a in ARMS}
arms={a:evaluate(a) for a in ARMS}
pair=paired()
prob=probability()
summary=dict(arms=arms,development=dev,resources=resources(samples),scoring=prob,
             gap={a:arms[a]['accuracy']-dev[a]['accuracy'] for a in ARMS},
             wall=dur(sessions[0]["start"],sessions[-1]["end"]),
             panel=dur(sessions[2]["panel"],sessions[-2]["completed"]))
if __name__=="__main__":
    save('metrics.json',summary)
    save('paired.json',pair)
