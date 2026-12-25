import sys,os,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bench as b
from raven.chat.turn import _system_prompt
from quality import cases
b.lab /= 'adaptive'
os.chdir(b.lab)
system=_system_prompt(conversation=True)
def render(q,effort,sysmsg=system):
    msgs=[dict(role='system',content=sysmsg)] if sysmsg else []
    for j,v in enumerate(q.split('|TURN|')):
        msgs.append(dict(role=['user','assistant'][j%2],content=v))
    return api('/apply-template',dict(messages=msgs,chat_template_kwargs=dict(reasoning_effort=effort,enable_thinking=effort!='off')))['prompt']
def execute(suite,port,proc,n,save,prefix,mode):
    global api
    api=lambda path,data:b.request(port,path,data)
    if suite=='probe':
        print(api('/tokenize',dict(content='</think>',parse_special=True)))
        for e in ('low','off','high','xhigh'):
            p=render('hello',e)
            print(p[:85],repr(p[-90:]))
            r=api('/completion',dict(prompt=p,n_predict=1,n_probs=10,temperature=1,samplers=['temperature'],seed=41))
            print(str(r.get('completion_probabilities'))[:580],flush=True)
    else:
        from trial import test
        test(sys.argv[2],api,render,system,save)
b.execute=execute
if not b.ora._reference_mac() or 'llama-server' in b.cmd('ps','-A','-o','comm'):sys.exit('busy or incompatible')
b.original=b.sample()
b.guard(b.original,b.original)
t=b.now()
b.ora.verify_shards(b.model)
b.verification=b.now()-t
b.run(sys.argv[1]+':20:base:256:'+sys.argv[2])
