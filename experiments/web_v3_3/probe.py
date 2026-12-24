import json,os,sys
from pathlib import Path
from experiments.web_v3_1.runner import guard,append,stamp,workspace_lock
from .native import launch
from .mechanisms import Meter,payload
from .tests import synthetic
HERE=Path(__file__).resolve().parent

def probes():
    sys.addaudithook(guard)
    synthetic()
    meter=Meter()
    class Cancel(Exception): pass
    path=HERE/"technical.jsonl"
    try:
        with launch(sys.argv[1]) as (srv,fd):
            for q in ("Tulis huruf pertama dari kata rumput.","Pilih satu simbol dari daftar. Berapa kali simbol # muncul di sini ###?"):
                rows={}
                for a in "BCD":
                    r=dict(arm=a,at=stamp(),q=q)
                    meter.measure_one(srv,fd,r,payload(srv.connection[1],q,a))
                    append(path,r)
                    rows[a]=r
                    print(a,r["margin"],r.get("rank"),r["body_bytes"],r["server_cpu_s"],r["seconds"],flush=True)
                assert rows["B"]["reported_logp"]==rows["C"]["reported_logp"]
                assert abs(rows["B"]["margin"]-rows["D"]["margin"])<=2e-5
            raise Cancel
    except Cancel:
        with workspace_lock():
            assert srv.connection[2].poll() is not None
            append(path,dict(cleanup=stamp(),lock=True))

if __name__=="__main__":
    probes()
