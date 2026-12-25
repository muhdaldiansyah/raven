import json,glob,statistics as st
rows=[json.loads(x) for x in open('EXPERIMENTS.jsonl')]
for run in sorted(set(r['id'] for r in rows)):
    samples=[json.loads(x) for x in open('raw/'+run+'.vm')]
    print(run,'thermal',max(x['thermal'] for x in samples),'pressure',max(x['pressure'] for x in samples),'swap',max(x['swap'] for x in samples)-samples[0]['swap'])
    data=[r for r in rows if r['id']==run and 'key' in r and (run!='a1' or r['mode']=='probe')]
    for m in dict.fromkeys(r['mode'] for r in data):
        d=[r for r in data if r['mode']==m]
        if m.startswith('probe'):
            print(m,len(d),"see verify.py for raw logits")
            continue
        chat=[r for r in d if r['ok']==None]
        score=[r for r in d if r['ok']!=None]
        print(m,len(d),'correct',sum(r['ok'] for r in score),'/',len(score),'errors',[(r['key'],r['stop'],r['answer'][:24]) for r in score if not r['ok']])
        if chat:print('chat median', {k:st.median(r[k] for r in chat if r[k]!=None) for k in ['ttft','hidden','elapsed']})
