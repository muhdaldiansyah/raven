"""Run from repo root through offline.sh. No oracle, key or previous result is used for inference."""
import argparse
import ctypes
import subprocess
import hashlib
import json
import os
import sys
import threading
from datetime import date
from pathlib import Path
from time import monotonic

from experiments.web_v3.runner import append, stamp, frozen, PANEL
from raven.engine.server import _managed_server_locked
from raven.engine.profiles import ORA_M2
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
from .mechanisms import request, measure, IDS

HERE = Path(__file__).resolve().parent
ORDER = ("ABDC","BCAD","CDBA","DACB")


def monitor(out, stop, active):
    # macOS PROC_PIDTASKINFO, second uint64 is pti_resident_size.
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    buf = (ctypes.c_uint64*16)()
    while not stop.is_set():
        rss = {}
        for pid in (os.getpid(),active[1]):
            if pid and lib.proc_pidinfo(pid,4,0,buf,128)>=16:
                rss[str(pid)] = buf[1]//1024
        level,swap = subprocess.check_output(["sysctl","-n","kern.memorystatus_vm_pressure_level",
                                               "vm.swapusage"],text=True).splitlines()
        append(out/"resources.jsonl",dict(at=stamp(),case=active[0],rss_kib=rss,pressure=level,swap=swap))
        stop.wait(1)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def guard(event,args):
    if event=="socket.connect" and isinstance(args[1],tuple) and args[1][0]!="127.0.0.1":
        raise PermissionError("Loopback only")


def check():
    for line in (HERE/"freeze.sha256").read_text().splitlines():
        h,name = line.split()
        if digest((HERE/name).read_bytes())!=h:
            raise ValueError(name)
    tech=json.loads((HERE/"technical.json").read_text())
    if (tech[0]["labels"]!=tech[1]["labels"] or len(tech[0]["labels"])!=2
            or tech[0]["n"]!=248320 or tech[0]["scored"]!=tech[1]["scored"]
            or abs(sum(tech[0]["scored"]["relative"].values())-1)>1e-10 or tech[0]["chosen"]>=0
            or tech[-1]["text"] not in IDS or any(r["finish"]!="stop" for r in tech[-4:])):
        raise ValueError("Preflight mismatch")
    tok=json.loads((HERE/"tokenization.json").read_text())
    for label,t in IDS.items():
        v=tok["variants"][label]
        if not v["boundary"] or v["suffix"]!=[t]:
            raise ValueError("Token boundary")


def panel(server,cases,out,active,thread):
    port,alias,child,_=server.connection
    active[1]=child.pid
    if not thread.is_alive():
        raise RuntimeError("Monitor stopped")
    cmd=child.args
    flags={k:cmd[cmd.index(k)+1] for k in ("--ctx-size","--reasoning","--n-cpu-moe","--n-gpu-layers","--host","--parallel")}
    if (server.profile!=ORA_M2 or Path(cmd[0]).resolve().parent.name!="llama-b13368"
            or list(flags.values())!=["4096","off","20","999","127.0.0.1","1"]
            or Path(cmd[cmd.index("-m")+1]).name!=ADVANCED_MODEL or "--offline" not in cmd
            or "--no-cache-prompt" not in cmd):
        raise ValueError("Unexpected runtime")
    append(out/"sessions.jsonl",dict(ready=stamp(),server=child.pid,model=ADVANCED_MODEL,
            profile=server.profile.name,build="b13368",flags=flags,date=date.today().isoformat()))
    for i,c in enumerate(cases):
        payloads={a:request(alias,c["question"],a) for a in "ABCD"}
        if not all(p["messages"]==payloads["B"]["messages"] for a,p in payloads.items() if a!="A"):
            raise ValueError("prompt mismatch")
        for arm in ORDER[i%4]:
            p=payloads[arm]
            if (p["temperature"],p["seed"],p["cache_prompt"],p["tool_choice"])!=(0,271828,False,"none"):
                raise ValueError("sampling mismatch")
            active[0]=[c["id"],arm]
            row=dict(id=c["id"],arm=arm,at=stamp(),route="INVALID",
                     messages_sha256=digest(json.dumps(p["messages"],sort_keys=True).encode()))
            start=monotonic()
            try:
                measure(row,port,alias,child,p)
            except Exception as e:
                row.update(error=str(e)[:320],seconds=monotonic()-start)
            append(out/(arm+".jsonl"),row)
            active[0]=None
            print(c["id"],arm,round(row["seconds"],2),row.get("error","ok"),flush=True)
            if child.poll() is not None or not thread.is_alive():
                raise RuntimeError("Server or monitor exited")


def main():
    sys.addaudithook(guard)
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",default="results",type=str)
    args=parser.parse_args()
    if Path(args.out).name!=args.out:
        raise ValueError("Use a new directory name")
    check()
    cases=frozen("cases.json",PANEL)
    out=HERE/args.out
    out.mkdir()
    active,stop=[None,None],threading.Event()
    thread=threading.Thread(target=monitor,args=(out,stop,active),daemon=True)
    append(out/"sessions.jsonl",dict(start=stamp(),pid=os.getpid(),freeze=digest((HERE/"freeze.sha256").read_bytes())))
    thread.start()
    try:
        with workspace_lock() as lock, _managed_server_locked(lock,settings=ModelSettings(ADVANCED_MODEL,runtime="llama.cpp")) as server:
            panel(server,cases,out,active,thread)
    finally:
        stop.set()
        thread.join()
        append(out/"sessions.jsonl",dict(end=stamp()))


if __name__=="__main__":
    main()
