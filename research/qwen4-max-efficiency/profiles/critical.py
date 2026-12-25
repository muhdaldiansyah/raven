"""Recompute per-layer host intervals on a pinned Ora 26/14 trace."""
import collections
import json
import statistics
import sys
from pathlib import Path

trace = Path(sys.argv[1])
def union(intervals):
    merged = []
    for a,b in sorted(intervals):
        assert a > 0 and b >= a
        if merged and merged[-1][1] >= a:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a,b])
    return merged

def duration(intervals):
    return sum(b-a for a,b in union(intervals))/1e6

def overlap(xs,ys):
    return sum(max(0,min(b,d)-max(a,c)) for a,b in union(xs) for c,d in union(ys))/1e6

buffers = collections.defaultdict(list)
events = []
nodes = collections.defaultdict(list)
for line in trace.read_text().splitlines():
    kind, *r = line.split('\t')
    if kind in {'C','M','W'}:
        t,u,tag = r
        assert not events or int(t) >= events[-1][2]
        events.append((kind, int(t), int(u), tag))
        key = kind + tag
    elif kind == 'G':
        assert events[-1][0] == 'W'
        buffers[len(events)-1].append(tuple(map(int,r[:2])))
    elif kind == 'N':
        assert r[0] == key[1:]
        nodes[key].append(r[1:])
starts = [i for i,(k,t,u,a) in enumerate(events)
          if k == 'C' and nodes[k+a][0][4] == 'per_layer_token_embd.weight']
cycles = []
for start, end in zip(starts, starts[1:] + [len(events)]):
    e = events[start:end]
    if nodes['C'+e[0][-1]][0][3] != '16':
        continue
    graph = [i for i,v in enumerate(e) if v[0] != 'W']
    assert len(graph) == 54
    row = collections.Counter()
    layers = []
    for l in range(26):
        m,c,next_m = graph[2*l+1:2*l+4]
        assert (e[m][0],e[c][0],e[next_m][0]) == ('M','C','M')
        assert 'ffn_moe_topk-'+str(l) in [a[1] for a in nodes['M'+e[m][-1]]]
        cpu = nodes['C'+e[c][-1]]
        assert [a[0] for a in cpu] == ['MUL_MAT_ID','MUL_MAT_ID','GLU','MUL_MAT_ID']
        assert cpu[0][-2:] == [f'CPU#hc_mixed-{l} (reshaped)#0',f'CPU#ffn_moe_topk-{l}#0']
        assert nodes['M'+e[next_m][-1]][0][4] == f'MTL0#ffn_moe_down-{l}#0'
        waits = e[m+1:c]
        assert [a[-1] for a in waits] == ['25414','25414']
        layers.append([(v[2]-v[1])/1e6 for v in (e[m], *waits, e[c])])
    tail = graph[-1]
    assert nodes['M'+e[tail][-1]][-1][1] == 'result_output'
    assert e[tail+1][-1] == '218b4'
    for i,(k,t,u,a) in enumerate(e[:tail+2]):
        label = ('input' if not i else 'expert') if k=='C' else (
            'tail_encode' if i==tail else 'encode') if k=='M' else (
            'tail_wait' if i==tail+1 else 'copy_wait' if a=='25414' else 'other_sync')
        row[label] += (u-t)/1e6
    row['core'] = (e[tail+1][2]-e[0][1])/1e6
    row['gaps'] = row['core'] - sum(v for k,v in row.items() if k!='core')
    if buffers:
        work = [pair for i in range(start,start+tail+2) for pair in buffers[i]]
        assert min(a for a,b in work) >= e[0][1] and max(b for a,b in work) <= e[tail+1][2]
        row['gpu'] = duration(work)
        row['gpu_in_wait'] = overlap(work,[(a,b) for k,a,b,_ in e if k=='W'])
        row['gpu_in_cpu'] = overlap(work,[(a,b) for k,a,b,_ in e if k=='C'])
        row['gpu_in_encode'] = overlap(work,[(a,b) for k,a,b,_ in e if k=='M'])
        row['gpu_tail'] = duration(buffers[start+tail+1])
        assert len(work)==35
        assert len(buffers[start+tail+1])==9
        assert all(len(buffers[start+graph[2*i+1]+1]) == 1 for i in range(26))
        row['gpu_front_wait'] = overlap(work,[(a,b) for k,a,b,pc in e if k=='W' and pc=='25414'])
        for i,(a,b) in enumerate(buffers[start+tail+1]):
            row[f'gpu_tail_cb{i}']=(b-a)/1e6
    cycles.append((row,layers))
records = [json.loads(l) for l in Path('EXPERIMENTS.jsonl').read_text().splitlines()]
cases = [r for r in records if r['id']==trace.stem and 'timing' in r]
assert len(cases)==2
n = cases[1]['timing']['predicted_n']-1
assert len(cycles)==2*n and cases[0]['timing']['predicted_n']==n+1
for case,s in zip(cases,(cycles[:n],cycles[n:])):
    avg = {k:statistics.mean(r[k] for r,l in s) for k in s[0][0]}
    avg['wall'] = case['timing']['predicted_ms']/n
    avg['outside'] = avg['wall']-avg['core']
    avg['logical_expert_GBps'] = 189923328 / avg['expert']/1e6
    layers = [[statistics.mean(l[i][j] for r,l in s) for j in range(4)] for i in range(26)]
    print(json.dumps(dict(case=case['case'], n=n, means_ms=avg,
        first_wait_min_ms=min(x[1] for r,l in s for x in l),
        second_wait_max_ms=max(x[2] for r,l in s for x in l),
        layer_columns=['encode','first_sync','second_sync','cpu_expert'],layers_ms=layers)))
