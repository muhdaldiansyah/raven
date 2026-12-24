"""Frozen, single-server A/B/C panel. Model inputs never include the key."""
import argparse
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from types import SimpleNamespace

from raven.authorization import ActionClass, AuthorizationDecision
from raven.chat import web, web_auto, web_sources
from raven.engine import stream
from raven.engine.context import _count_text_tokens
from raven.engine.profiles import ORA_M2
from raven.engine.server import _managed_server_locked
from raven.errors import RavenError
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
from . import router

HERE = Path(__file__).resolve().parent
CLOCK = time.monotonic
PANEL = "10bafb97acde303e4cda77c66f7fc64bd52954f8b4ae0259f17ac8d3ba5dc0b7"
ORACLE = "c63ba9804f88c9b7bd025fa47b42a2500b05ecda3f159e997cfe1c3cac1465cb"


def frozen(name, digest):
    raw = (HERE / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise RavenError("Frozen file changed: " + name)
    return json.loads(raw)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def append(path, data):
    with path.open("a", encoding="utf8") as f:
        print(json.dumps(data, ensure_ascii=False), file=f, flush=True)
        os.fsync(f.fileno())


def delay(header, retry):
    seconds = 60 * 2**retry
    if header:
        try:
            seconds = max(seconds, int(header) if header.isdecimal() else
                          math.ceil(parsedate_to_datetime(header).timestamp() - time.time()))
        except (ValueError, TypeError, OverflowError):
            pass
    return seconds if seconds <= 180 else None


def monitor(out, stop, active):
    while not stop.is_set():
        ps = subprocess.check_output(["ps", "-axo", "pid=,ppid=,rss=,comm="], text=True)
        rows = [line.split(None, 3) for line in ps.splitlines()]
        owned = {p: int(r) for p, parent, r, *_ in rows if str(os.getpid()) in (p, parent)}
        system = subprocess.check_output(["sysctl", "-n", "kern.memorystatus_vm_pressure_level",
                                          "vm.swapusage"], text=True).splitlines()
        append(out / "resources.jsonl", dict(at=stamp(), case=active[0], rss_kib=owned,
                                             pressure=system[0], swap=system[1]))
        stop.wait(1)


def generate(row, port, alias, payload, **kwargs):
    if (payload["temperature"],payload["seed"],payload["cache_prompt"]) != (0,271828,False):
        raise RavenError("Unexpected sampling configuration")
    start = CLOCK()
    call = dict(at=stamp(), phase="decision" if row["arm"]=="C" and not row["model"]
                else "local" if row["route"]=="LOCAL" else "read" if row["http"] else "plan")
    row["model"].append(call)
    buf = []
    def receive(chunk):
        call.setdefault("ttft", CLOCK()-start)
        if call["phase"]=="decision" and "prefix_s" not in call:
            buf.append(chunk)
            if "".join(buf).strip().partition("\n")[0].strip() in ("LOCAL", "SEARCH"):
                call["prefix_s"] = CLOCK()-start

    res = stream._stream_completion(port, alias, payload, on_text=receive, **kwargs)
    call.update(seconds=CLOCK()-start, text=res.text, finish=res.finish, input=res.input_tokens,
                output=res.output_tokens, tps=res.decode_tps, predicted_ms=res.predicted_ms)
    return res


def online(row, case, server):
    if not case["public"]:
        row["blocked"] = True
        return
    question = case["question"]
    plan = []
    port, alias, child, _ = server.connection

    def approve(req):
        terms = req.arguments.get("terms")
        if (plan or req.tool_name != "web" or req.action_class != ActionClass.READ_ONLY
                or req.arguments.get("query") != question or not isinstance(terms, tuple)
                or not 1 <= len(terms) <= 3 or "mcp.parallel.ai" not in req.summary
                or web_sources.destination(question)[:2] != ("mcp.parallel.ai", "/mcp")):
            raise RavenError("Authorization denied")
        plan.extend(terms)
        row["plan"] = terms
        return AuthorizationDecision(True)

    def retrieve(query, cancel, child_poll, deadline):
        if not plan or query != [question, plan.pop(0)]:
            raise RavenError("Unapproved request")
        for retry in range(3):
            if len(row["http"]) >= 3 or child_poll() is not None or cancel.is_set() or CLOCK() >= deadline:
                raise RavenError("Request budget exhausted or server stopped")
            event = dict(at=stamp(), terms=query[1], retry=retry)
            row["http"].append(event)
            start = CLOCK()
            try:
                proc = subprocess.run([sys.executable, "-ISB", str(HERE/"transport.py")],
                                      input=json.dumps(query), text=True, capture_output=True,
                                      check=True, timeout=min(12, deadline-start))
                data = json.loads(proc.stdout)
            except (subprocess.SubprocessError, OSError, ValueError) as exc:
                event["error"] = type(exc).__name__
                raise RavenError(event["error"]) from exc
            finally:
                event["seconds"] = CLOCK()-start
            event.update(data["meta"], **data["result"])
            if "error" not in event:
                return data["result"]
            wait = delay(event.get("retry_after"), retry)
            if event.get("status") != 429 or len(row["http"])>=3 or not wait or CLOCK()+wait >= deadline:
                raise RavenError(event["error"])
            event["backoff"] = wait
            time.sleep(wait)

    # Load a private instance so instrumentation never alters production modules.
    spec = importlib.util.spec_from_file_location("raven.chat._v3_auto", web_auto.__file__)
    auto = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auto)
    auto.web = SimpleNamespace(_match=web._match, _retrieve=retrieve)
    auto._stream_completion = lambda *a, **kw: generate(row, *a, **kw)
    reply = auto.research(question, port, alias, server.profile.context, 512,
                          server.profile.turn_seconds, threading.Event(), child.poll, approve, None)
    row.update(answer=reply.text, matched=reply.text.startswith("Search excerpt (unverified)"))


def run_case(case, arm, oracle, server, counts):
    row = dict(id=case["id"], arm=arm, at=stamp(), model=[], http=[], answer="",
               route=oracle[str(case["id"])] if arm=="B" else "LOCAL" if arm=="A" else None)
    start = CLOCK()
    try:
        if row["route"] != "SEARCH":
            port, alias, child, _ = server.connection
            payload = router.prompt(alias, case["question"], arm=="C")
            res = generate(row, port, alias, payload, child_poll=child.poll,
                           timeout_seconds=server.profile.turn_seconds)
            if arm=="C":
                row["route"], row["answer"] = router.parse(res.text)
                row["prefix_tokens"] = counts.get(row["route"])
            else:
                row["answer"] = res.text
            if res.finish != "stop":
                row["truncated"] = True
                if arm=="C":
                    row["route"] = "INVALID"
                return row
        if row["route"]=="SEARCH":
            online(row, case, server)
    except (RavenError, OSError) as exc:
        row["error"] = str(exc)
    finally:
        row["seconds"] = CLOCK()-start
    return row


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--live", action="store_true", required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--resume", action="store_true")
    args = cli.parse_args()
    cases = frozen("cases.json", PANEL)
    oracle = frozen("oracle.json", ORACLE)
    out = args.out
    files = [HERE/name for name in ("cases.json","oracle.json","key.json","protocol.md",
                                     "runner.py","router.py","transport.py")]
    files.extend(Path(m.__file__) for m in (web_auto,web,web_sources))
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    with workspace_lock() as lock:
        manifest = out/"manifest.json"
        if args.resume:
            if json.loads(manifest.read_text()) != hashes:
                raise RavenError("Snapshot mismatch")
        else:
            out.mkdir(parents=True)
            (out/"date.json").write_text(json.dumps(datetime.now().date().isoformat()))
            manifest.write_text(json.dumps(hashes, indent=2))
        journal = out/"started.jsonl"
        started = {(r["id"],r["arm"]) for r in map(json.loads,journal.read_text().splitlines())} if journal.exists() else set()
        for arm in "ABC":
            path = out/(arm+".jsonl")
            done = {r["id"] for r in map(json.loads,path.read_text().splitlines())} if path.exists() else set()
            for n,a in started:
                if a==arm and n not in done:
                    append(path,dict(arm=a,id=n,incomplete=True,error="Interrupted",route=None,
                                     model=[],http=[],answer="",seconds=None))
        stop, active = threading.Event(), [None]
        thread = threading.Thread(target=monitor, args=(out,stop,active),daemon=True)
        append(out/"sessions.jsonl",dict(start=stamp(),pid=os.getpid()))
        thread.start()
        try:
            with _managed_server_locked(lock,settings=ModelSettings(ADVANCED_MODEL,runtime="llama.cpp")) as server:
                if server.profile != ORA_M2:
                    raise RavenError("Unexpected profile")
                port, _, child, _ = server.connection
                cmd = child.args
                flags = {k:cmd[cmd.index(k)+1] for k in ("--ctx-size","--reasoning","--n-cpu-moe")}
                if (Path(cmd[0]).resolve().parent.name != "llama-b13368" or
                        list(flags.values()) != ["4096","off","20"] or Path(cmd[cmd.index("-m")+1]).name != ADVANCED_MODEL):
                    raise RavenError("Unexpected command")
                counts = {s:_count_text_tokens(port,s,deadline=CLOCK()+5,cancel_event=None) for s in ("LOCAL","SEARCH")}
                append(out/"sessions.jsonl",dict(ready=stamp(),server=child.pid,model=ADVANCED_MODEL,
                                                 profile=server.profile.name,counts=counts,flags=flags,build="b13368"))
                for i,case in enumerate(cases):
                    for arm in ("ABC","BCA","CAB")[i%3]:
                        if (case["id"],arm) in started:
                            continue
                        if datetime.now().date().isoformat() != json.loads((out/"date.json").read_text()):
                            raise RavenError("Run date changed")
                        active[0] = [case["id"],arm]
                        append(journal,dict(at=stamp(),id=case["id"],arm=arm))
                        row = run_case(case,arm,oracle,server,counts)
                        append(out/(arm+".jsonl"),row)
                        print(case["id"],arm,row["route"],round(row["seconds"],1),row.get("error",""),flush=True)
                        active[0] = None
                        if child.poll() is not None or not thread.is_alive():
                            raise RavenError("Server or monitor stopped")
        finally:
            stop.set()
            thread.join()
            append(out/"sessions.jsonl",dict(end=stamp()))


if __name__ == "__main__":
    main()
