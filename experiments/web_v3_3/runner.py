"""Run from the root via offline.sh. No oracle or historical routes."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from time import monotonic,sleep
from raven.engine.context import template_tokens
from raven.engine.profiles import _pressure_level
from experiments.web_v3_1.runner import append,digest,stamp,guard,monitor
from experiments.web_v3_2.runner import preflight
from .mechanisms import Meter,payload
from .native import launch

HERE=Path(__file__).resolve().parent
OUT=HERE/"results"
LOG=OUT/"sessions.jsonl"
CFG=json.loads((HERE/"config.json").read_text())
CASES=json.loads((HERE/"cases.json").read_text())


def health():
    therm=subprocess.run(["pmset","-g","therm"],capture_output=True,text=True,timeout=5)
    level=_pressure_level()
    append(LOG,dict(health=stamp(),pressure=level,therm=therm.stdout,rc=therm.returncode))
    return level==1 and not any("CPU_Speed_Limit" in s and s.split("=")[-1].strip()!="100"
                                for s in therm.stdout.splitlines())


def gate(rows):
    b=rows["B"]
    for a in "BCD":
        r=rows[a]
        z=r["tensor"]
        if (r["route"]!=b["route"] or abs(r["margin"]-b["margin"])>CFG["atol"] or
            abs(z["SEARCH"]-z["LOCAL"]-r["margin"])>CFG["atol"] or
            z["index"]!=b["tensor"]["index"]):
            raise RuntimeError("Pilot equivalence failed")


def execute(srv,fd,meter,active,thread,done):
    port,alias,child,_=srv.connection
    for j,c in enumerate(CASES):
        i=c["id"]
        rows=done.setdefault(i,{})
        if len(rows)==4:
            if j<12:
                gate(rows)
            continue
        for _ in range(11):
            if health():
                break
            append(LOG,dict(cooldown=stamp(),seconds=30))
            sleep(30)
        else:
            raise RuntimeError("Persistent pressure")
        ps={a:payload(alias,c["question"],a) for a in "ABCD"}
        ts=[template_tokens(port,p,deadline=monotonic()+10,cancel_event=None) for p in ps.values()]
        if not all(t==ts[0] for t in ts) or not all(
            digest(json.dumps(p["messages"],sort_keys=True).encode())==c["messages_sha256"] for p in ps.values()):
            raise ValueError("Historical message or token mismatch")
        for a in CFG["order"][j%4]:
            if a in rows:
                continue
            if child.poll()!=None or not thread.is_alive():
                raise RuntimeError("Telemetry or server stopped")
            r=dict(arm=a,id=i,at=stamp(),route="INVALID",messages_sha256=c["messages_sha256"],
                   tokens_sha256=digest(json.dumps(ts[0]).encode()))
            append(OUT/"started.jsonl",r)
            active[0]=[i,a]
            try:
                meter.measure_one(srv,fd,r,ps[a])
                if r["input"]!=len(ts[0]):
                    raise ValueError("Input length mismatch")
            except BaseException as exc:
                r.update(error=repr(exc)[:500],route="INVALID")
                raise
            finally:
                active[0]=None
                append(OUT/f"{a}.jsonl",r)
            rows[a]=r
        if j<CFG["pilot_n"]:
            gate(rows)
        if j==11:
            append(LOG,dict(pilot_pass=stamp()))
        print(j+1,i,*[round(rows[a]["seconds"],3) for a in "ABCD"],flush=True)


def lines(path):
    return list(map(json.loads,path.read_text().splitlines())) if path.exists() else []


def main():
    sys.addaudithook(guard)
    for path in [HERE.parent/"web_v3/oracle.json",HERE.parent/"web_v3_2/oracle.json",
                 HERE.parent/"web_v3_1/results/D.jsonl"]:
        try:
            path.read_bytes()
        except PermissionError:
            continue
        raise RuntimeError("Isolation failure")
    freeze=digest((HERE/"freeze.sha256").read_bytes())
    done={}
    if sys.argv[2:]==["--resume"]:
        if lines(LOG)[0]["freeze"]!=freeze:
            raise RuntimeError("Different freeze")
        for a in "ABCD":
            for r in lines(OUT/f"{a}.jsonl"):
                done.setdefault(r["id"],{})[a]=r
        for r in lines(OUT/"started.jsonl"):
            i,a=r["id"],r["arm"]
            if a not in done.setdefault(i,{}):
                r["error"]="interrupted"
                append(OUT/f"{a}.jsonl",r)
                done[i][a]=r
    else:
        OUT.mkdir()
    append(LOG,dict(start=stamp(),runner=os.getpid(),freeze=freeze))
    active,stop=[None,None],threading.Event()
    thread=threading.Thread(target=monitor,args=(HERE,stop,active),daemon=True)
    thread.start()
    try:
        meter=Meter()
        with launch(sys.argv[1]) as (srv,fd):
            child=srv.connection[2]
            active[1]=child.pid
            append(LOG,dict(ready=stamp(),server=child.pid,flags=child.args[7:]))
            if child.args[child.args.index("--flash-attn")+1]!="on":
                raise ValueError("Flash mismatch")
            preflight(srv,meter,OUT,CFG)
            append(LOG,dict(panel=stamp()))
            execute(srv,fd,meter,active,thread,done)
            append(LOG,dict(completed=stamp()))
            health()
    except BaseException as e:
        append(LOG,dict(error=repr(e)[:400],at=stamp()))
        raise
    finally:
        stop.set()
        thread.join()
        append(LOG,dict(end=stamp()))

if __name__=="__main__":
    main()
