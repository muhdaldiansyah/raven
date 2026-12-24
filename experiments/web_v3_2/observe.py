"""Read-only Python monitoring of the unmodified V3.1 calls."""
import json
import sys
from http.client import HTTPResponse
from time import monotonic
from raven.engine.sse import _parse_sse_chunk
from experiments.web_v3_1 import mechanisms as m


class Observer:
    def __init__(self):
        self.row = None
        self.fns = {HTTPResponse.read.__code__:"read",json.loads.__code__:"json",
                    m.score.__code__:"score",_parse_sse_chunk.__code__:"sse"}
        mon = sys.monitoring
        mon.use_tool_id(3,"routing-observer")
        mon.register_callback(3,mon.events.PY_START,self.start)
        mon.register_callback(3,mon.events.PY_RETURN,self.finish)
        for code in self.fns:
            mon.set_local_events(3,code,mon.events.PY_START | mon.events.PY_RETURN)

    def start(self,code,offset):
        if self.row is not None:
            self.t[code]=monotonic()

    def finish(self,code,offset,value):
        r=self.row
        if r is None or code not in self.t:
            return
        name=self.fns[code]
        elapsed=monotonic()-self.t.pop(code)
        if r["arm"]=="D":
            if name=="read" and isinstance(value,bytes):
                r.update(body_bytes=len(value),body_read_s=elapsed)
            elif name=="json" and isinstance(value,dict) and value.get("choices"):
                c=value["choices"][0]
                r.update(json_s=elapsed,sample=c["message"].get("content"),finish=c["finish_reason"],
                         timings=value.get("timings"))
            elif name=="score":
                r["score_s"]=elapsed
        elif name=="sse":
            obj=value[-1]
            if obj.get("timings"):
                r["timings"]=obj["timings"]
            for choice in obj.get("choices",[]):
                delta=choice.get("delta",{})
                if delta.get("content"):
                    r.setdefault("chunks",[]).append(delta["content"])
                ids=delta.get("token_ids") or choice.get("token_ids")
                if ids:
                    r.setdefault("token_ids",[]).extend(ids)

    def run(self,r,port,alias,child,payload):
        self.t={}
        self.row=r
        try:
            m.measure(r,port,alias,child,payload)
        finally:
            self.row=None
        if r["arm"]=="D":
            r["candidate_mass"]=sum(r["p"].values())
