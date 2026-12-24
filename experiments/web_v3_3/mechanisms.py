"""A/B delegate to V3.1. C scans b13368 compact JSON. D reads two pre-sampler floats."""
import ctypes
import json
import math
import os
import re
from time import monotonic, process_time
import sys
from http.client import HTTPResponse
from experiments.web_v3_1 import mechanisms as m
from experiments.web_v3_2.observe import Observer
from .native import read_rows

TIMEBASE=(ctypes.c_uint32*2)()
if ctypes.CDLL(None).mach_timebase_info(TIMEBASE)!=0:
    raise RuntimeError("Timebase unavailable")
TASK=ctypes.CDLL("/usr/lib/libproc.dylib")
IDS=tuple(m.IDS.values())
HEADER=re.compile(rb'\{"id":([0-9]{1,6}),"token":')
START=b'"top_logprobs":['
END=b']}]}}],"created":'


def cpu(pid):
    buf=(ctypes.c_uint64*16)()
    if TASK.proc_pidinfo(pid,4,0,buf,128)<32:
        raise RuntimeError("Missing process telemetry")
    return (buf[2]+buf[3])*TIMEBASE[0]/TIMEBASE[1]/1e9


def decide(ids, values):
    if len(values)!=2 or tuple(ids) not in (IDS,IDS[::-1]):
        raise ValueError("Invalid candidate IDs or length")
    scores=dict(zip(ids,values))
    delta=scores[42106]-scores[37787]
    if not math.isfinite(delta):
        return dict(route="INVALID")
    tail=math.exp(-abs(delta))
    lo=tail/(1+tail)
    hi=1/(1+tail)
    return dict(route="SEARCH" if delta>0 else "LOCAL" if delta<0 else "INVALID",
                margin=delta,relative=dict(LOCAL=lo if delta>0 else hi,SEARCH=hi if delta>0 else lo))


def select(raw):
    # Trusted pinned serializer. Quoted text inside JSON must escape the key quotes.
    start=raw.index(START)+len(START)
    end=raw.rindex(END,start)
    envelope=json.loads(raw[:start]+raw[end:])
    if envelope["choices"][0]["logprobs"]["content"][0]["top_logprobs"]!=[]:
        raise ValueError("Unexpected envelope")
    seen=bytearray(m.TOP)
    lp,rank={},{}
    count=0
    for count,match in enumerate(HEADER.finditer(raw,start,end),1):
        i=int(match[1])
        if i>=m.TOP or seen[i]:
            raise ValueError("Invalid vocabulary ID")
        seen[i]=1
        if i in IDS:
            pos=match.start()
            obj=json.loads(raw[pos:raw.index(b'}',pos,min(pos+180,end))+1])
            label=obj["token"]
            v=obj["logprob"]
            if m.IDS.get(label)!=i or obj["bytes"]!=list(label.encode()) or not math.isfinite(v) or v>0:
                raise ValueError("Bad candidate")
            lp[label]=v
            rank[label]=count
    if count!=m.TOP or len(lp)!=2:
        raise ValueError("Incomplete distribution")
    return envelope,dict(reported_logp=lp,rank=rank,returned=count,
                         **decide(IDS,[lp[k] for k in m.LABELS]))


def payload(alias,q,a):
    p=m.request(alias,q,"C" if a=="A" else "D")
    if a=="D":
        del p["logprobs"],p["top_logprobs"]
    return p


class Meter(Observer):
    def __init__(self):
        super().__init__()
        code=HTTPResponse.readline.__code__
        self.fns[code]="line"
        sys.monitoring.set_local_events(3,code,sys.monitoring.events.PY_START|sys.monitoring.events.PY_RETURN)

    def finish(self,code,offset,value):
        if self.row is not None and self.fns[code]=="line" and isinstance(value,bytes):
            self.row["body_bytes"]=self.row.get("body_bytes",0)+len(value)
        super().finish(code,offset,value)

    def optimized(self,r,port,p):
        conn=m.HTTPConnection("127.0.0.1",port,timeout=180)
        try:
            conn.request("POST","/v1/chat/completions",json.dumps(p,ensure_ascii=False).encode(),
                         {"Content-Type":"application/json"})
            with conn.getresponse() as response:
                t=monotonic()
                data=response.read(60_000_001)
                r.update(body_bytes=len(data),body_read_s=monotonic()-t)
                if response.status!=200 or len(data)>60_000_000:
                    raise ValueError((response.status,data[:200]))
        finally:
            conn.close()
        t=monotonic()
        if r["arm"]=="C":
            obj,score=select(data)
            r.update(score,select_s=monotonic()-t)
        else:
            obj=json.loads(data)
            r["json_s"]=monotonic()-t
        if obj["system_fingerprint"]!="b13368-7b923e60a" or obj["model"]!=p["model"]:
            raise ValueError("Server mismatch")
        u=obj["usage"]
        c=obj["choices"][0]
        r.update(timings=obj["timings"],sample=c["message"]["content"],finish=c["finish_reason"],
                 input=u["prompt_tokens"],output=u["completion_tokens"],
                 cached=u["prompt_tokens_details"]["cached_tokens"])

    def measure_one(self,srv,fd,r,p):
        port,alias,child,_=srv.connection
        a=r["arm"]
        pos=os.fstat(fd).st_size
        server0=cpu(child.pid)
        cpu0=process_time()
        t=monotonic()
        if a in "AB":
            r["arm"]="C" if a=="A" else "D"
            try:
                self.run(r,port,alias,child,p)
            finally:
                r["arm"]=a
        else:
            self.optimized(r,port,p)
        if a=="D":
            start=monotonic()
            row=read_rows(fd,pos,1)[0]
            r.update(decide(IDS,[row[k] for k in m.LABELS]),tensor=row)
            r["score_s"]=monotonic()-start
        r.update(seconds=monotonic()-t,client_cpu_s=process_time()-cpu0,server_cpu_s=cpu(child.pid)-server0)
        if a in "BC":
            first,last=read_rows(fd,pos,2)
            r.update(tensor=first,second_ns=last["ns"])
            if any(first[k]!=last[k] for k in ("index","LOCAL","SEARCH")):
                raise ValueError("Different sampler and reporting tensors")
        if r["timings"]["cache_n"]!=0 or r.get("cached",0)!=0 or (a!="A" and r["output"]!=1):
            raise ValueError("Cache or output mismatch")
