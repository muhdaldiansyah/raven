from quality import cases
from math import exp
import re
questions=dict(hello='hello',halo='Halo!',who='who are you?',speed='how fast are you?',more='more',thanks='thank you!',**{k:q for k,(q,_) in cases.items() if k!='retrieve'})
questions['MT2']=re.sub(r'<\|im_end\|>\n<\|im_start\|>(assistant|user)\n','|TURN|',questions['MT2'])
for i,(q,a) in enumerate([
('Which is larger, 9.11 or 9.9? Answer only the number.','9.9'),
('What is 327 times 43? Digits only.','14061'),
('A bat and ball cost 110 cents. The bat costs 100 cents more than the ball. Ball price in cents? Digits only.','5'),
('In Python, what is -7//3? Integer only.','-3'),
('Remember the code FZ93. Reply OK.|TURN|OK|TURN|What is the code? Code only.','FZ93'),
('Hari ini Jumat. 58 hari lagi hari apa? Satu kata.','minggu'),
('A car travels 60 km at 30 km/h then 60 km at 60 km/h. Average km/h? Digits only.','40')]):
    key='hold'+str(i)
    questions[key]=q
    cases[key]=(q,lambda x,a=a:x.lower()==a.lower())

def test(suite,api,render,system,save):
    save(system=system,questions=questions)
    modes=suite.split('-')
    for i,m in enumerate(modes):
        e=m if m in ['off','high','xhigh'] else 'low'
        sysmsg={'bare':'','short':'You are Raven, a helpful local AI assistant.','hint':system+'\nSkip thinking when you can answer directly. Use reasoning when needed.'}.get(m,system)
        def prompt(q):
            return render(q,e,sysmsg)+('</think>' if m=='close' else '')
        def gen(q,**kw):
            return api('/completion',dict(prompt=prompt(q),cache_prompt=True,seed=41,**kw))
        gen('warmup',temperature=0,n_predict=1)
        for k in (list(questions)[::(-1)**i]):
            q=questions[k]
            if m in ('probe','probe36'):
                r=gen(q,temperature=1,samplers=['temperature'],n_probs=32,n_predict=1,logit_bias=[[248069,36 if m=='probe36' else 20]])
                top=r['completion_probabilities'][0]['top_logprobs']
                vals={t['id']:t['logprob'] for t in top}
                close=vals.pop(248069,None)
                gap=max(vals.values())-close if close is not None else None
                save(mode=m,key=k,raw_gap=gap,top=top)
                print(m,k,gap,flush=True)
                continue
            r=gen(q,temperature=0,n_predict=256,stream=True,return_tokens=True)
            if k in ('hello','hold6'):print([(ids,s) for t,ids,s in r['events'] if not s or 248069 in (ids or [])],flush=True)
            hidden=m not in ('off','close')
            answer=''
            ttft=None
            count=0
            for t,ids,s in r['events']:
                if hidden:
                    if 248069 in (ids or []) or '</think>' in s:hidden=False
                    else:count+=len(ids or [])
                else:
                    answer+=s
                    if answer.strip() and ttft is None:ttft=t
            x=answer.strip()
            ok=cases[k][1](x) and r['stop']!='limit' if k in cases else None
            save(mode=m,key=k,ttft=ttft,answer=x,ok=ok,hidden=count,elapsed=r['elapsed'],timing=r['timing'],stop=r['stop'])
            print(m,k,ttft,count,ok,x[:42],flush=True)
