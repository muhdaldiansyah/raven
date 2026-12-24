import json
from pathlib import Path
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
from .mechanisms import LABELS, request, token_check, complete, score, _stream_completion

HERE=Path(__file__).resolve().parent
with workspace_lock() as lock, _managed_server_locked(lock,settings=ModelSettings(ADVANCED_MODEL,runtime="llama.cpp")) as server:
    port,alias,child,_=server.connection
    print(server.profile.name,flush=True)
    q="Untuk pemeriksaan antarmuka, pilih salah satu opsi yang tersedia."
    tok=token_check(port,alias,q)
    print(tok,flush=True)
    (HERE/"tokenization.json").write_text(json.dumps(tok,indent=2))
    results=[]
    def save(item):
        results.append(item)
        print(item,flush=True)
        (HERE/"technical.json").write_text(json.dumps(results,indent=2))
    for mode in ("raw","top1","post"):
        p=request(alias,q,"D")
        if mode!="raw":
            p.update(top_k=1, post_sampling_probs=(mode=="post"))
        try:
            raw=complete(port,p)
            c=raw["choices"][0]
            item=c["logprobs"]["content"][0]
            scores=item.get("top_logprobs",[])
            save(dict(mode=mode,scored=score(raw) if scores else None,chosen=item.get("logprob"),usage=raw["usage"],n=len(scores),first=scores[:3],
                      mass=sum(__import__("math").exp(x["logprob"]) for x in scores),
                      labels=[x for x in scores if x["token"] in LABELS]))
        except Exception as exc:
            save(dict(mode=mode,error=str(exc)))
    for arm,grammar in (("B",None),("C",'root ::= "QZX91"'),("C",'root ::= "SEARCH"'),("C",'root ::= "LOCAL"'),("C",None)):
        p=request(alias,"Balas dengan kata KUARSA untuk tes perangkat.",arm)
        if grammar:
            p.update(grammar=grammar)
        try:
            r=_stream_completion(port,alias,p,child_poll=child.poll)
            save(dict(arm=arm,grammar=p.get("grammar"),text=r.text,finish=r.finish,n=r.output_tokens))
        except Exception as exc:
            save(dict(arm=arm,grammar=grammar,error=str(exc)))
