"""Opt-in local Ora timing. Synthetic turns only, no input from user history."""

import time

clock = time.perf_counter
origin = clock()

import hashlib
import json
import os
import subprocess as sp
import sys
import threading
from http.client import HTTPConnection
from unittest.mock import patch

from raven.engine import server, runtime, context, stream, control
from raven.models.manager import managed_models
from raven.tui.foreground import InteractiveSession, Foreground
from raven.chat.session import ConversationSession

QUESTIONS = [
    "Nama saya Aldi dan saya tinggal di Jakarta. Balas OK saja.",
    "Siapa nama saya? Jawab satu kata.",
    "Saya sedang membuat proyek bernama Raven. Balas OK saja.",
    "Apa nama proyek saya? Jawab satu kata.",
    "Rangkum nama, kota dan proyek saya dalam satu kalimat pendek.",
]
LIMIT = 96
BINARY = "rust/target/release/raven-rs"
CONTROL = "Balas OK saja."


def ms(t):
    return round(1000 * (clock() - t), 3)


def log(**values):
    print(json.dumps(values, ensure_ascii=False), flush=True)


def health():
    level, swap = sp.check_output(
        ["sysctl", "-n", "kern.memorystatus_vm_pressure_level", "vm.swapusage"], text=True
    ).splitlines()
    return dict(pressure=int(level), swap=float(swap.split("used =")[1].split("M")[0]))


def sample(pid):
    data = {}
    for name, proc in [("app", os.getpid()), ("server", pid)]:
        row = sp.check_output(["ps", "-p", str(proc), "-o", "rss=,time=,pagein="], text=True).split()
        data[name] = row
    import ctypes

    buf = (ctypes.c_uint64 * 20)()
    if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 2, ctypes.byref(buf)) == 0:
        data.update(pageins=buf[6], disk_read=buf[18], footprint=buf[9])
    return dict(**health(), **data)


def safe(state):
    for _ in range(12):
        if state["pressure"] != 2 or state["swap"] > base["swap"] + 8:
            break
        time.sleep(2)
        state = health()
        log(paused=True, **state)
    if state["pressure"] != 1 or state["swap"] > base["swap"] + 8:
        raise SystemExit("memory stop")


def instrument(obj, name, metrics, label=None, capture=None):
    original = getattr(obj, name)

    def timed(*args, **kwargs):
        start = clock()
        value = original(*args, **kwargs)
        key = label or name
        if name == "_sha256_file":
            key = args[0].name
        metrics.setdefault(key, []).append(ms(start))
        if capture is not None:
            capture(value)
        return value

    setattr(obj, name, timed)


def digest(v):
    return hashlib.sha256(json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def lcp(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def foreground(m, question, stats, capture=None):
    t = clock()

    def mark(k):
        stats.setdefault(k, ms(t))

    def parse(*args, **kw):
        mark("sse")
        out = original(*args, **kw)
        v = out[-1]
        if stream.generated(v):
            mark("ttft")
            d = v["choices"][0]["delta"]
            if d.get("reasoning_content"):
                mark("reasoning")
            if d.get("content"):
                mark("content")
        if "timings" in v:
            stats["timings"] = v["timings"]
        return out

    original = stream._parse_sse_chunk
    request = HTTPConnection.request

    def send(conn, method, url, body=None, *a, **kw):
        if url == "/v1/chat/completions":
            mark("dispatch")
            stats["wire"] = digest(json.loads(body))
            if capture is not None:
                capture.append(body)
        return request(conn, method, url, body, *a, **kw)

    with patch.object(stream, "_parse_sse_chunk", parse), patch.object(HTTPConnection, "request", send):
        tx = Foreground(m, m.session, None, question, LIMIT, True)
        reply = None
        try:
            reply = tx.generate(
                *m.runtime[:3],
                on_text=lambda s: mark("visible") if s.strip() else None,
                on_event=None,
                on_authorize=None,
                on_notice=None,
            )
        finally:
            committed = tx.finish(reply)
    stats.update(
        total=ms(t), answer=reply.text, finish=reply.finish, committed=committed, prompt=reply.input_tokens
    )
    if not committed:
        raise RuntimeError(stats)


def conversation(m):
    chat = InteractiveSession(m, None, LIMIT)
    previous = prior_slot = []
    ids = []
    stats = {}
    instrument(context, "template_tokens", stats, "tokenize", ids.append)
    instrument(m, "admit_foreground", stats, "admission")
    for i, q in enumerate(QUESTIONS):
        stats.clear()
        ids.clear()
        foreground(m, q, stats)
        current = ids[-1]
        state = sample(m.runtime[2].pid)
        log(
            turn=i + 1,
            **stats,
            ids=digest(current),
            counts=len(ids),
            previous_lcp=lcp(previous, current),
            slot_input_lcp=lcp(prior_slot, current),
            **state,
        )
        safe(state)
        previous = prior_slot = current
        if i + 1 == len(QUESTIONS):
            continue
        ids.clear()
        old = m.last_warmup
        start = clock()
        chat.after_commit()
        job = m.last_warmup
        if job is not old:
            joined(job)
            elapsed = ms(start)
            status, timings, _, _ = job.snapshot()
            prior_slot = ids[-1] if ids else []
            state = sample(m.runtime[2].pid)
            log(
                background=i + 1,
                elapsed=elapsed,
                outcome=status,
                timings=timings,
                prompt=len(prior_slot),
                **state,
            )
            safe(state)


def guard_start(*args, **kwargs):
    if args[7] is not server.ORA_M2 or not server.local_path(server.ora._PREFILL).is_file():
        raise RuntimeError("expected pinned Ora only")
    if sp.run(["pgrep", "-x", "llama-server"], stdout=sp.DEVNULL).returncode != 1:
        raise RuntimeError("existing llama-server")
    return start_server(*args, **kwargs)


def joined(job):
    job.join(60)
    if not job.done or job.outcome != "done":
        raise RuntimeError("prefix preparation incomplete")


def controls(m):
    """One prepared prefix, one priming turn, then warm P/R/direct/R/P replays."""
    port, alias, child = m.runtime[:3]
    question = CONTROL
    body = []
    ids = []
    counts = {}
    instrument(context, "template_tokens", counts, "tokenize", ids.append)
    instrument(m, "admit_foreground", counts, "admission")
    t = clock()
    m.warm()
    first = m.last_warmup
    joined(first)
    elapsed = ms(t)
    m.warm()
    if m.last_warmup is not first or first.outcome != "done":
        raise RuntimeError("duplicate or failed preparation")
    state = sample(child.pid)
    log(background="startup", elapsed=elapsed, timings=first.timings, duplicate_skipped=True, **state)
    safe(state)
    for arm in ("prime", "python", "rust", "direct", "rust", "python"):
        m.session.reset()
        counts.clear()
        if arm in ("prime", "python"):
            foreground(m, question, counts, body)
            if arm == "prime":
                prime = ids[-1]
            if body[-1] != body[0] or ids[-1] != prime:
                raise RuntimeError("Python replay mismatch")
            counts.update(token_digest=digest(ids[-1]), prefix_lcp=lcp(ids[0], ids[-1]))
        elif arm == "rust":
            with sp.Popen(
                [BINARY, "--attach", str(port), alias, "--max-tokens", str(LIMIT)],
                stdin=sp.PIPE,
                stdout=sp.PIPE,
            ) as rust:
                if rust.stdout.read(7) != b"raven> ":
                    raise RuntimeError("Rust attach failed")
                try:
                    out, _ = rust.communicate((question + "\n/metrics\n/exit\n").encode(), timeout=90)
                except sp.TimeoutExpired:
                    rust.kill()
                    raise
                answer, metrics, _ = out.decode().split("raven> ")
                result = json.loads(metrics)
                counts.update(
                    answer=answer.strip(),
                    timings=result["timings"],
                    dispatch=result["prep_ms"],
                    ttft=result["prep_ms"] + result["first_ms"],
                    visible=result["prep_ms"] + result["visible_ms"],
                    total=result["total_ms"],
                )
        else:
            conn = HTTPConnection("127.0.0.1", port, timeout=60)
            t = clock()
            conn.request("POST", "/v1/chat/completions", body[0], {"Content-Type": "application/json"})
            parts = []
            with conn.getresponse() as r:
                for raw in stream._iter_sse_events(r):
                    if raw == b"[DONE]":
                        break
                    v = json.loads(raw)
                    counts.setdefault("sse", ms(t))
                    if v.get("timings"):
                        counts["timings"] = v["timings"]
                    if stream.generated(v):
                        counts.setdefault("ttft", ms(t))
                        text = v["choices"][0]["delta"].get("content")
                        if text:
                            counts.setdefault("visible", ms(t))
                            parts.append(text)
            conn.close()
            counts.update(total=ms(t), answer="".join(parts), wire=digest(json.loads(body[0])))
        state = sample(child.pid)
        log(arm=arm, **counts, **state)
        safe(state)
        m.confirm_idle()
    # Resume the synthetic archive at the point interrupted by memory pressure.
    m.session.reset()
    m.session.resume(zip(QUESTIONS[:3], ["OK", "Aldi", "OK"]))
    for i in (3, 4):
        counts.clear()
        m.warm()
        job = m.last_warmup
        joined(job)
        state = sample(child.pid)
        log(background=i, resumed=True, timings=job.timings, outcome=job.outcome, **state)
        safe(state)
        counts.clear()
        foreground(m, QUESTIONS[i], counts)
        state = sample(child.pid)
        log(
            turn=i + 1,
            resumed=True,
            slot_input_lcp=lcp(ids[-2], ids[-1]),
            ids=digest(ids[-1]),
            **counts,
            **state,
        )
        safe(state)


def wire_check(path):
    """Offline fixture. Capture Rust's request with no weights or live inference."""
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from raven.chat.turn import normal_payload, _system_prompt
    from raven.engine import reasoning, encode_request
    from datetime import date

    with open(path) as f:
        info, *events = map(json.loads, f)
    alias = info["argv"][8]
    reference = next(e for e in events if e.get("arm") == "python")
    system = _system_prompt(conversation=True)
    recorded = sp.check_output(["git", "show", "8f21b86:rust/src/system.txt"], text=True)
    assert recorded.replace("{date}", str(date.today())) == system
    q = normal_payload(alias, system, CONTROL, LIMIT, cache_prompt=True)
    q.update(chat_template_kwargs={"enable_thinking": True, "reasoning_effort": "low"})
    expected = {"reasoning_budget_tokens": LIMIT - reasoning.reserve(LIMIT), **q}
    seen = {}

    class Capture(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            data = {
                "/props": dict(
                    model_alias=alias,
                    build_info="b13368-7b923e60a",
                    total_slots=1,
                    default_generation_settings={"n_ctx": 4096},
                    model_path=info["argv"][2],
                ),
                "/apply-template": {"prompt": "fixture"},
                "/tokenize": {"tokens": [1]},
            }
            if self.command == "POST":
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 <= length <= 65536:
                    self.send_error(413)
                    return
                seen[self.path] = self.rfile.read(length)
            self.send_response(200 if self.path in data else 400)
            self.end_headers()
            self.wfile.write(json.dumps(data.get(self.path, {})).encode())

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Capture) as fixture:
        worker = threading.Thread(target=fixture.serve_forever, daemon=True)
        worker.start()
        try:
            sp.run(
                [BINARY, "--attach", str(fixture.server_port), alias, "--max-tokens", str(LIMIT)],
                input=CONTROL + "\n/exit\n",
                text=True,
                capture_output=True,
                timeout=10,
                check=True,
            )
        finally:
            fixture.shutdown()
            worker.join()
    rust = seen["/v1/chat/completions"]
    assert json.loads(rust) == expected
    assert json.loads(seen["/apply-template"]) == {k: v for k, v in q.items() if k != "stream"}
    assert json.loads(seen["/tokenize"]) == {"content": "fixture", "add_special": True, "parse_special": True}
    log(
        equal_payload=True,
        python_bytes=len(encode_request(expected)),
        rust_bytes=len(rust),
        same_order=digest(expected) == digest(json.loads(rust)),
        python_wire_matches_log=digest(expected) == reference["wire"],
        recorded_tokens=reference["token_digest"],
    )


if __name__ == "__main__":
    init = ms(origin)
    if len(sys.argv) == 3 and sys.argv[1] == "wire":
        wire_check(sys.argv[2])
        sys.exit()
    if len(sys.argv) != 2 or sys.argv[1] not in ("before", "after", "control"):
        sys.exit("expected before, after, control or wire CONTROL_JSONL")
    mode = sys.argv[1]
    if mode == "after":
        os.environ["RAVEN_ORA_WARMUP"] = "startup"
    elif os.environ.get("RAVEN_ORA_WARMUP"):
        sys.exit("unset RAVEN_ORA_WARMUP first")
    base = health()
    safe(base)
    if os.environ.get("RAVEN_ORA_PREFILL") == "0":
        raise SystemExit("restore verified Ora defaults")
    if mode == "control" and not os.access(BINARY, os.X_OK):
        sys.exit("build the release comparison client at 8f21b86 first")
    revision = sp.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    changes = sp.check_output(["git", "diff", "HEAD", "--", "raven"])
    startup = {}
    start_server = server._start
    server._start = guard_start
    for obj, name in [
        (server, "find_artifact"),
        (server, "resolve"),
        (server.ora, "verify_shards"),
        (runtime, "_sha256_file"),
        (server.ora, "launch_environment"),
        (server, "_start"),
        (server, "_server_command"),
        (server, "_wait_ready"),
    ]:
        instrument(obj, name, startup)
    config = clock()
    with managed_models(deferred=True, session=ConversationSession(), max_tokens=LIMIT) as m:
        if (
            not m.settings
            or m.settings.model != server.ADVANCED_MODEL
            or m.settings.reasoning != "on"
            or m.settings.speculative != "off"
        ):
            raise RuntimeError("select Ora low without speculation")
        config_ms = ms(config)
        stamp = clock()
        m.ensure_local(threading.Event())
        ready = ms(stamp)
        port, alias, child, _ = m.runtime
        attach = clock()
        status, props = control._http_get_json(port, "/props", 2)
        if status != 200 or props["model_alias"] != alias or props["build_info"] != "b13368-7b923e60a":
            raise RuntimeError("incompatible server")
        attached = ms(attach)
        state = sample(child.pid)
        log(
            mode=mode,
            revision=revision,
            diff_sha256=hashlib.sha256(changes).hexdigest(),
            warmup=os.environ.get("RAVEN_ORA_WARMUP", "full"),
            init=init,
            config_ms=config_ms,
            base=base,
            launch=ready,
            attach=attached,
            stages=startup,
            argv=child.args,
            **state,
        )
        safe(state)
        if mode in ("before", "after"):
            conversation(m)
        elif mode == "control":
            controls(m)
