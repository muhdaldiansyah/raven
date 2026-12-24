"""Once, before inference. Never called from the runner."""
import json, random
from pathlib import Path
from experiments.web_v3_1.runner import digest, ORDER
from experiments.web_v3_1 import mechanisms as m
here=Path(__file__).resolve().parent
old=here.parent/'web_v3_2'
cfg=json.loads((old/'config.json').read_text())
cfg.update(commit="7b923e60af99239b876f33c192b736623ab573cf",order=ORDER,atol=0.00002,
           direct_prefill=True,flash="on",pilot_n=12,relative_floor=1e-6)
pilot,rest=[],[]
for panel,source,chosen in [(31,here.parent/'web_v3',[1,2,28,35]),(32,old,[12,22,26,35,54,60,62,76])]:
    ref=here.parent/f'web_v3_{panel-30}'/'results'
    history=[{r['id']:r for r in map(json.loads,(ref/f'{a}.jsonl').read_text().splitlines())} for a in "CD"]
    for c in json.loads((source/'cases.json').read_text()):
        i=c['id']
        p=m.request('ALIAS',c['question'],'D')
        h=digest(json.dumps(p['messages'],sort_keys=True).encode())
        assert all(hist[i]['messages_sha256']==h for hist in history)
        (pilot if i in chosen else rest).append(dict(id=f"V{panel}-{i:03}",question=c['question'],messages_sha256=h))
rng=random.Random(271828)
rng.shuffle(pilot)
rng.shuffle(rest)
assert len(pilot)==12 and len(rest)==108
for name,data in [('config',cfg),('cases',pilot+rest)]:
    with (here/(name+'.json')).open('x') as f:
        print(json.dumps(data,indent=2,ensure_ascii=False),file=f)
