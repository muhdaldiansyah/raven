"""Logical tensor payload proxy from packed GGUF spans. No DRAM counters."""
import collections
import json
import re
from pathlib import Path

a,b=json.loads(Path('environment/gguf.json').read_text())
t = a['tensors']
order = sorted(t,key=lambda x:t[x][2])
refs = {v for r in Path('raw/split.tsv').read_text().splitlines()
        if r.startswith('N') for v in r.split('\t')[6:]}
assert all(k in refs for k in t if not k.startswith('blk.40.'))
assert order[-1].startswith('blk.40.')
out = collections.Counter()
for k,j in zip(order,order[1:]):
    dims,typ,off = t[k]
    size = t[j][2]-off
    layer = re.match(r'blk\.(\d+)\.',k)
    if not layer:
        if k == 'token_embd.weight':
            out['one_token_row'] += size//dims[1]
        else:
            out['output'] += size
        continue
    i = int(layer[1])
    if i>=40:
        continue
    if '_exps.' in k:
        assert dims[2]==256
        out['expert_cpu' if i<26 else 'expert_gpu'] += size//256*8
    elif '_shexp.' in k:
        out['shared'] += size
    elif '.ple_' in k:
        out['ple_projection_and_conv'] += size
    elif '.ffn_gate_inp.' in k:
        out['router'] += size
    else:
        out['other_block'] += size
assert b['tensors']['per_layer_token_embd.weight'][:2] == [[128,160003584],20]
out['ple_rows'] = 16*72
out['all'] = sum(out.values())
print(json.dumps(out,indent=2))
