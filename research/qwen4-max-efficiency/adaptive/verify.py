import sys; sys.path.insert(0,"..")
import json, math, statistics
from trial import cases,questions
rows=[json.loads(l) for l in open('EXPERIMENTS.jsonl')]
def select(run,mode):
    return {r['key']:r for r in rows if r['id']==run and r.get('mode')==mode}
scores={}
for mode in ['low','off','close']:
    d=select('a2',mode)
    assert d.keys()==questions.keys()
    for k,r in d.items():
        if k in cases:
            assert (cases[k][1](r['answer']) and r['stop']!='limit')==r['ok']
        assert r['ttft'] is None or r['ttft']<=r['elapsed']
    scores[mode]={k for k in d if d[k]['ok']}
    print(mode,'lost',scores['low']-scores[mode],'gained',scores[mode]-scores['low'])
    print('chat',[(k,round(r['ttft'],2) if r['ttft'] else None, r['hidden'],r['timing']['cache_n']) for k,r in d.items() if k not in cases])
probe=select('a1','probe')
assert probe.keys()==questions.keys()
repeat=select('a2','probe36')
gaps={}
for k,r in probe.items():
    top=r['top']
    assert len(top)==32
    if k in repeat:
        assert repeat[k]['top']==top,k
    lp={t['id']:t['logprob'] for t in top}
    gap=max(lp.values())-lp.get(248069,min(lp.values()))
    gaps[k]=gap
    print(k,'gap','=' if 248069 in lp else '>=',round(gap,2),'upper bound P(close)',format(math.exp(-gap),'.2g'))
print('repeat',len(repeat))
for bias in [0,.5,1,2,4,8]:
    print('greedy skip',bias,[k for k,g in gaps.items() if g<bias])
for mode in scores:
    chat=[r for k,r in select('a2',mode).items() if k not in cases]
    print(mode,'prefill / residual (s)',statistics.median(r['timing']['prompt_ms']/1000 for r in chat),statistics.median(r['ttft']-r['timing']['prompt_ms']/1000 for r in chat))
