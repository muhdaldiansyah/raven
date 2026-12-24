"""Two-arm offline holdout. Only the questions and runtime configuration enter this process."""
import argparse
import json
import os
import sys
import threading
from pathlib import Path
from time import monotonic

from experiments.web_v3_1 import mechanisms as m
from experiments.web_v3_1.runner import (append, digest, guard, monitor, stamp, ORA_M2,
        ADVANCED_MODEL, ModelSettings, workspace_lock, _managed_server_locked)
from .observe import Observer

HERE=Path(__file__).resolve().parent


def preflight(server,observer,folder,config):
    port,alias,child,_=server.connection
    args=child.args
    flags={k:args[args.index(k)+1] for k in ("--ctx-size","--reasoning","--n-cpu-moe","--n-gpu-layers","--host","--parallel")}
    if (server.profile!=ORA_M2 or Path(args[0]).resolve().parent.name!="llama-b13368" or
        list(flags.values())!=["4096","off","20","999","127.0.0.1","1"] or
        Path(args[args.index("-m")+1]).name!=ADVANCED_MODEL or "--offline" not in args or "--no-cache-prompt" not in args):
        raise RuntimeError("Profile mismatch")
    for arm in "CD":
        if m.request("ALIAS","QUESTION",arm)!=config["payloads"][arm]:
            raise RuntimeError("Frozen payload mismatch, including date")
    path=folder/"preflight.jsonl"
    q="Untuk pemeriksaan antarmuka, pilih salah satu opsi yang tersedia."
    tokens=m.token_check(port,alias,q)
    if tokens!=json.loads((HERE.parent/"web_v3_1/tokenization.json").read_text()):
        raise RuntimeError("Template or boundary mismatch")
    append(path,dict(at=stamp(),flags=flags,model=ADVANCED_MODEL,build="b13368",tokens=tokens))
    for arm in "CD":
        r=dict(arm=arm,at=stamp())
        observer.run(r,port,alias,child,m.request(alias,q,arm))
        append(path,r)
        if r["route"] not in m.IDS or r["input"]!=tokens["prompt_tokens"]:
            raise RuntimeError("Probe mismatch")
        if arm=="D" and (r["returned"]!=248320 or r["cached"] or not r["body_bytes"] or not r["json_s"]):
            raise RuntimeError("Incomplete score vector or telemetry")
    # A forced non-label string verifies the server enforces GBNF on the same endpoint.
    p=m.request(alias,"Uji teknis. Balas KUARSA.","C")
    p["grammar"]='root ::= "QZX91"'
    probe=m._stream_completion(port,alias,p,child_poll=child.poll)
    append(path,dict(at=stamp(),forced=probe.text,finish=probe.finish))
    if (probe.text,probe.finish)!=("QZX91","stop"):
        raise RuntimeError("Grammar unsupported")


def run(server,cases,observer,folder,active,thread,started):
    port,alias,child,_=server.connection
    for i,c in enumerate(cases):
        payload={a:m.request(alias,c["question"],a) for a in "CD"}
        if payload["C"]["messages"]!=payload["D"]["messages"]:
            raise RuntimeError("Message mismatch")
        for a in ("CD" if i%2==0 else "DC"):
            if (c["id"],a) in started:
                continue
            if child.poll() is not None or not thread.is_alive():
                raise RuntimeError("Server or telemetry unavailable")
            row=dict(id=c["id"],arm=a,at=stamp(),route="INVALID",
                     messages_sha256=digest(json.dumps(payload[a]["messages"],sort_keys=True).encode()))
            append(folder/"started.jsonl",row)
            active[0]=[c["id"],a]
            start=monotonic()
            try:
                observer.run(row,port,alias,child,payload[a])
            except Exception as e:
                row.update(error=repr(e)[:400],seconds=monotonic()-start,route="INVALID")
            active[0]=None
            append(folder/(a+".jsonl"),row)
            print(c["id"],a,round(row["seconds"],2),row.get("error","ok"),flush=True)


def main():
    sys.addaudithook(guard)
    cli=argparse.ArgumentParser()
    cli.add_argument("--resume",action="store_true")
    cli.add_argument("--out",default="results")
    args=cli.parse_args()
    if Path(args.out).name!=args.out:
        raise ValueError("Invalid output directory")
    for name in ["metadata","oracle","rationale","review"]:
        try:
            with (HERE/(name+".json")).open("rb"):
                raise RuntimeError("Evaluation data accessible")
        except PermissionError:
            pass
    folder=HERE/args.out
    config=json.loads((HERE/"config.json").read_text())
    cases=json.loads((HERE/"cases.json").read_text())
    if len(cases)!=80 or any(set(c)!={"id","question"} for c in cases):
        raise ValueError("Invalid panel")
    resources=HERE if args.out=="results" else folder
    session=folder/"sessions.jsonl"
    freeze=digest((HERE/"freeze.sha256").read_bytes())
    started=set()
    if args.resume:
        if json.loads(session.read_text().splitlines()[0])["freeze"]!=freeze:
            raise RuntimeError("Snapshot mismatch")
        journal=folder/"started.jsonl"
        for r in map(json.loads,journal.read_text().splitlines() if journal.exists() else []):
            started.add((r["id"],r["arm"]))
        for a in "CD":
            path=folder/(a+".jsonl")
            done={r["id"] for r in map(json.loads,path.read_text().splitlines())} if path.exists() else set()
            for n,arm in started:
                if a==arm and n not in done:
                    append(path,dict(id=n,arm=a,route="INVALID",error="interrupted",seconds=None))
        if len(started)==160:
            return
    else:
        folder.mkdir()
    active,stop=[None,None],threading.Event()
    thread=threading.Thread(target=monitor,args=(resources,stop,active),daemon=True)
    observer=Observer()
    append(session,dict(start=stamp(),pid=os.getpid(),freeze=freeze))
    thread.start()
    try:
        with workspace_lock() as lock, _managed_server_locked(lock,settings=ModelSettings(ADVANCED_MODEL,runtime="llama.cpp")) as server:
            active[1]=server.connection[2].pid
            append(session,dict(ready=stamp(),server=active[1]))
            preflight(server,observer,folder,config)
            append(session,dict(panel=stamp()))
            run(server,cases,observer,folder,active,thread,started)
            append(session,dict(completed=stamp()))
    finally:
        stop.set()
        thread.join()
        append(session,dict(end=stamp()))


if __name__=="__main__":
    main()
