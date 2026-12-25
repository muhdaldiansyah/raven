"""Cross-check stored numbers directly from PLE-delimited blocks, not via replay code."""
from pathlib import Path
import csv
import hashlib
import json
import re

data = json.loads(Path("raw/forecast.json").read_text())
assert hashlib.sha256(Path("raw/route.csv").read_bytes()).hexdigest()==data['sha256']
batches = []
for row in csv.reader(open('raw/route.csv')):
    if row[0]=='ple':
        assert (len(row)-3)%16==0
        batches.append(((len(row)-3)//16, []))
    elif batches[-1][0]==1:
        assert row[:3]==[f"ffn_moe_topk-{len(batches[-1][1])}","1","0"]
        batches[-1][1].append(tuple(map(int,row[3:])))
assert [n for n,_ in batches]==[2,21,4]+[1]*47+[19,4]+[1]*47+[20,4]+[1]*47
assert all(len(step)==40 for n,step in batches if n==1)
trace = [s for n,s in batches[-47:]]
blocks = {16:66,17:74,22:82}
sizes = [0]*40
for name,(shape,typ,_) in json.load(open('environment/gguf.json'))[0]['tensors'].items():
    m = re.fullmatch(r'blk\.(\d+)\.ffn_(?:gate|up|down)_exps.weight',name)
    if m and int(m[1])<40:
        sizes[int(m[1])] += blocks[typ]*shape[0]*shape[1]//256
assert sizes == data["sizes"] and sum(sizes)*8 == 294912000
test = data['test'][0]
reuse = sum(len(set(a)&set(b)) for s,t in zip(trace,trace[1:]) for a,b in zip(s,t))
assert test['forecasts']['0']['previous_8']['useful']==reuse
for mb in (256,512,1024,2048):
    cache = {}
    hits = 0
    bytes_miss = 0
    used = 0
    for step in trace:
        for layer,ids in enumerate(step):
            for ident in ids:
                key = (layer,ident)
                if key in cache:
                    hits += 1
                    del cache[key]
                else:
                    bytes_miss += sizes[layer]
                    used += sizes[layer]
                cache[key] = sizes[layer]
            while used>mb*2**20:
                used -= cache.pop(next(iter(cache)))
    measured = test['cache'][f'lru_{mb}']
    assert measured['hits']==hits and measured['bytes_missed']==bytes_miss
    print(mb,hits,bytes_miss)
assert test['forecasts']['512']['previous_8']['issued']==0
print('reuse',reuse,'of',len(trace)*320)
