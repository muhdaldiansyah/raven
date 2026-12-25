import os, sys, time, json, ctypes, re, shutil, socket, http.client, threading, subprocess as sp
from pathlib import Path
from contextlib import ExitStack
from time import monotonic as now

lab = Path(__file__).resolve().parent
os.chdir(lab)
root = Path(os.environ.get("RAVEN_ROOT", lab.parents[2] / "raven")).resolve()
sys.path.insert(0, str(root))
from raven.engine import ora, profiles
from raven.models.registry import find_artifact, ADVANCED_MODEL

exe = root / "bin/llama-b13368/llama-server"
model = find_artifact(ADVANCED_MODEL)
lib = ctypes.CDLL("/usr/lib/libproc.dylib")


def cmd(*a):
    return sp.check_output(a, text=True, timeout=4).strip()


def sample(pid=0):
    pressure, swap = cmd("sysctl", "-n", "kern.memorystatus_vm_pressure_level", "vm.swapusage").splitlines()
    vm = {k: int(v.strip(". ")) for k, v in re.findall(r"^([^:\n]+):\s+(\d+)\.", cmd("vm_stat"), re.M)}
    batt = cmd("pmset", "-g", "batt")
    s = dict(
        time=time.time(),
        pressure=int(pressure),
        swap=float(re.search(r"used =\s*([.\d]+)M", swap)[1]),
        thermal=int(cmd("environment/thermal")),
        ac="AC Power" in batt,
        battery=int(re.search(r"(\d+)%", batt)[1]),
        disk=shutil.disk_usage(".").free,
        disk0=cmd("iostat", "-Id", "disk0").splitlines()[-1],
        pages={
            k: vm[k]
            for k in [
                "Pages wired down",
                "Pages free",
                "Pages inactive",
                "Pages speculative",
                "Anonymous pages",
                "File-backed pages",
                "Swapouts",
                "Pageins",
            ]
        },
    )
    if pid:
        buf = (ctypes.c_uint64 * 20)()
        if lib.proc_pid_rusage(pid, 2, ctypes.byref(buf)) == 0:
            s["ps"] = cmd("ps", "-p", str(pid), "-o", "%cpu=,rss=,pagein=") if pid else ""
            s.update(cpu_ns=buf[2] + buf[3], pageins=buf[6], rss=buf[8], footprint=buf[9], disk_read=buf[18])
    return s


def guard(s, base):
    if (
        s["pages"]["Swapouts"] > base["pages"]["Swapouts"]
        or s["pressure"] != 1
        or s["thermal"] >= 2
        or s["swap"] > base["swap"] + 8
        or s["disk"] < 10 * 2**30
        or (not s["ac"] and s["battery"] <= 20)
        or s["pages"]["Pages wired down"] > 800000
    ):
        raise RuntimeError("guard " + str(s))


def request(port, url, data=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    t = now()
    try:
        c.request(
            "POST" if data else "GET",
            url,
            json.dumps(data) if data else None,
            {"Content-Type": "application/json"},
        )
        r = c.getresponse()
        if r.status != 200:
            raise ValueError(r.read()[:400])
        if not data or not data.get("stream"):
            return json.load(r)
        events = []
        for line in r:
            if not line.startswith(b"data:") or b"[DONE]" in line:
                continue
            d = json.loads(line[5:])
            if "error" in d:
                raise RuntimeError(d)
            if d.get("tokens") or d.get("content"):
                events.append([now() - t, d.get("tokens"), d.get("content")])
            if d.get("stop"):
                break
        return dict(
            events=events,
            elapsed=now() - t,
            timing=d["timings"],
            cached=d.get("tokens_cached"),
            stop=d.get("stop_type"),
        )
    finally:
        c.close()


prompts = [
    "Explain the difference between recursion and iteration with a Python example.",
    "Jelaskan bagaimana hujan terbentuk lalu mengapa pelangi muncul.",
    "Write a polite email requesting a change to a train reservation.",
]


def chatml(p):
    return "<|im_start|>user\n" + p + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def tasks(port, suite, n):
    if suite in ("raven", "native"):
        return
    if suite == "retrieval":
        for i in [340, 650]:
            p = (
                "Find the one station code in the records. "
                + "Train service is operating normally. " * i
                + "The station code is BY472. "
                + "Bus service is operating normally. " * i
                + "Return only the station code."
            )
            yield (
                str(i),
                dict(
                    prompt=chatml(p),
                    n_predict=n,
                    cache_prompt=False,
                ),
            )
        return
    if suite == "quality":
        from quality import cases

        for key, (p, _) in cases.items():
            yield (
                key,
                dict(
                    prompt=chatml(p),
                    n_predict=n,
                    cache_prompt=False,
                ),
            )
        return
    if suite in ("prefix", "transfer"):
        head = "Summarize the following text. " + ("Rain falls in the hills and collects in a lake. " * 20)
        endings = ([" Explain."] if suite == "prefix" else []) + [" Briefly."] * 2
        for j, ending in enumerate(endings):
            yield (
                str(j),
                dict(
                    prompt=head + ending,
                    cache_prompt=suite == "prefix" and j == 1,
                    n_predict=n,
                    ignore_eos=True,
                ),
            )
        return
    if suite == "long":
        seq = enumerate(prompts * 2)
    elif suite == "route":
        seq = [(str(i) + "0", p) for i, p in enumerate(prompts)]
    else:
        seq = [("00", prompts[0]), ("01", prompts[0])]
    for key, p in seq:
        yield str(key), dict(prompt=chatml(p), n_predict=n, ignore_eos=True, cache_prompt=False)


def options(stack, mode, split, prefix):
    args = list(profiles.ORA_M2.args)
    args[args.index("20")] = split
    if split == "40":
        args[args.index("999")] = "0"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "GGML_", "DYLD_"))}
    if mode in ("off", "cache", "allcpu"):
        env["RAVEN_ORA_PREFILL"] = "0"
    else:
        env.pop("RAVEN_ORA_PREFILL", None)
    env = ora.launch_environment(stack, env, str(exe))
    binary = exe
    if mode in ("latest", "df", "newmtp"):
        binary = lab / "environment/b13710/llama-server"
        env.pop("DYLD_INSERT_LIBRARIES")
        if "5090ef288" not in sp.check_output([binary, "--version"], stderr=sp.STDOUT, text=True):
            raise ValueError("build")
        if mode == "df":
            args += [
                "-md",
                str(lab / "environment/dflash-q4.gguf"),
                "--spec-type",
                "draft-dflash2",
                "--spec-draft-n-max",
                "3",
            ]
        if mode == "newmtp":
            args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1"]
    if mode in ("cache", "allcpu"):
        args[args.index("--n-gpu-layers") + 1] = "999"
        if mode == "cache":
            args += ["--moe-cache-mib", "512"]
    if mode == "ngram":
        args += [
            "--spec-type",
            "ngram-simple",
            "--spec-ngram-simple-size-n",
            "4",
            "--spec-ngram-simple-size-m",
            "3",
        ]
    if mode == "eco":
        args += [
            "--poll",
            "0",
            "--poll-batch",
            "0",
            "--spec-type",
            "draft-mtp",
            "--spec-draft-n-max",
            "1",
        ]
    if mode == "t3":
        args[args.index("--threads") + 1] = "3"
    if mode == "kv":
        args += ["-ctk", "q8_0", "-ctv", "q8_0"]
    if mode.startswith("m") and mode[1:].isdigit():
        args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", mode[1:]]
    if mode == "timed":
        env["DYLD_INSERT_LIBRARIES"] += ":" + str(lab / "profiles/mtp.dylib")
        env["RAVEN_MTP_TRACE"] = str(prefix.with_suffix(".csv"))
        args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1", "-lv", "4"]
    if mode == "adapt":
        args += [
            "--spec-type",
            "draft-mtp",
            "--spec-draft-n-max",
            "3",
            "--spec-draft-p-min",
            "0.65",
            "-lv",
            "4",
        ]
    if mode == "nocp":
        args[args.index("--ctx-checkpoints") + 1] = "0"
    if mode == "combo":
        args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1", "-ctk", "q8_0", "-ctv", "q8_0"]
    if mode == "mem":
        args += ["-lv", "4"]
    if mode == "route":
        env["DYLD_INSERT_LIBRARIES"] += ":" + str(lab / "profiles/routes.dylib")
        env["RAVEN_ROUTES"] = str(prefix.with_suffix(".csv"))
    if mode in ("split", "gpu"):
        env["DYLD_INSERT_LIBRARIES"] += ":" + str(lab / f"profiles/{mode}.dylib")
        env["RAVEN_SPLIT_TRACE"] = str(prefix.with_suffix(".tsv"))
    return binary, env, args


def execute(suite, port, proc, n, save, prefix, mode):
    if suite == "native":
        from native_case import test

        save(native=test(port, request, root))
    if suite == "raven":
        from raven.chat.turn import stream_chat
        from raven.engine import reasoning

        reasoning.ORA[port] = "ora"
        for q in ("Hitung 17 × 23. Angka saja.", "Hitung 17 × 23. Angka saja."):
            seen = []
            t0 = now()
            a = stream_chat(
                port,
                "ora",
                q,
                max_tokens=512,
                context_size=4096,
                child_poll=proc.poll,
                cache_prompt=True,
                on_text=lambda x: seen.append(now() - t0),
            )
            save(
                application=dict(
                    answer=a.text,
                    finish=a.finish,
                    first_visible=seen[0] if seen else None,
                    elapsed=now() - t0,
                    input=a.input_tokens,
                    output=a.output_tokens,
                    tps=a.decode_tps,
                )
            )
        del reasoning.ORA[port]
    for case, data in tasks(port, suite, int(n)):
        data.update(temperature=0, seed=41, stream=True, return_tokens=True)
        r = request(port, "/completion", data)
        save(case=case, data=data, **r)
        print(prefix.name, case, r["timing"], flush=True)
        if mode == "mem" and case == "01":
            with prefix.with_suffix(".map").open("x") as m:
                sp.run(["vmmap", "-summary", str(proc.pid)], stdout=m, stderr=m, timeout=25)


def run(spec):
    ident, split, mode, n, *opts = spec.split(":")
    if not re.fullmatch("[a-zA-Z0-9_-]+", ident) or not 16 <= int(split) <= 40:
        raise ValueError("run ID or split")
    if len(opts) > 1 and int(opts[1]) not in (2048, 4096, 8192, 16384, 32768):
        raise ValueError("ctx")
    if not 1 <= int(n) <= 1024:
        raise ValueError("output")
    suite = opts[0] if opts else mode
    prefix = lab / "raw" / ident
    base = sample()
    guard(base, original)
    log = prefix.with_suffix(".log").open("x+b")

    def save(**kw):
        with open("EXPERIMENTS.jsonl", "a") as f:
            print(json.dumps(dict(id=ident, spec=spec, time=time.time(), **kw)), file=f)

    with ExitStack() as stack, socket.socket() as sock, log:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        binary, env, args = options(stack, mode, split, prefix)
        ctx = int(opts[1]) if len(opts) > 1 else 4096
        if ctx != 4096:
            args += ["-lv", "4"]
        command = [
            str(binary),
            "-m",
            str(model.files[0]),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--alias",
            "ora",
            "--parallel",
            "1",
            "-c",
            str(ctx),
            "--jinja",
            "--offline",
            "--no-context-shift",
            "--reasoning",
            "on" if suite == "raven" else "off",
            "--cache-ram",
            "0",
            "--no-cache-prompt",
            "--no-webui",
            *args,
        ]
        save(start=base, verification=verification, binary=binary.parent.name, args=command[3:])
        t = now()
        proc = sp.Popen(command, env=env, stdout=log, stderr=log, start_new_session=True)
        done = threading.Event()
        errors = []

        def monitor():
            try:
                with prefix.with_suffix(".vm").open("x") as f:
                    while proc.poll() is None:
                        s = sample(proc.pid)
                        print(json.dumps(s), file=f, flush=True)
                        guard(s, original)
                        if now() - t > 900:
                            raise TimeoutError()
                        if done.wait(0.45):
                            break
            except Exception as e:
                errors.append(str(e))
                proc.terminate()
                try:
                    proc.wait(5)
                except sp.TimeoutExpired:
                    proc.kill()

        th = threading.Thread(target=monitor)
        th.start()
        try:
            while proc.poll() is None and now() - t < 120:
                try:
                    request(port, "/health")
                    break
                except (OSError, ValueError):
                    time.sleep(0.08)
            else:
                raise RuntimeError("startup")
            load = now() - t
            props = request(port, "/props")
            if props["default_generation_settings"]["n_ctx"] != ctx:
                raise ValueError("context")
            if binary != exe:
                pass  # upstream stock, no Raven hooks
            elif ctx == 4096:
                ora.verify_startup(log, ctx, prefill=ora.direct_prefill(env))
            elif os.pread(log.fileno(), 1048576, 0).count(b"skipped shard 1 WILLNEED") != 1:
                raise ValueError("filter")
            save(load=load)
            execute(suite, port, proc, n, save, prefix, mode)
        finally:
            proc.terminate()
            try:
                proc.wait(6)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
            done.set()
            th.join()
            save(exit=proc.returncode, errors=errors)
            if errors:
                raise RuntimeError(errors)


if __name__ == "__main__":
    original = sample()
    guard(original, original)
    print(original, flush=True)
    if os.sysconf("SC_PAGESIZE") != 16384 or not ora._reference_mac():
        raise SystemExit("requires M2 16 GiB")
    if "llama-server" in cmd("ps", "-A", "-o", "comm"):
        raise SystemExit("busy")
    t = now()
    ora.verify_shards(model)
    verification = now() - t
    guard(sample(), original)
    for spec in sys.argv[1:]:
        if os.getenv("NOMINAL") == "1":
            for attempt in range(121):
                check = sample()
                guard(check, original)
                if check["thermal"] == 0:
                    break
                time.sleep(5)
            else:
                raise SystemExit("thermal recovery incomplete")
        statefile = Path("STATE.json")

        def state(running):
            s = json.loads(statefile.read_text())
            s["running"] = running
            s["experiments"] = list(dict.fromkeys([*s.get("experiments", []), spec.split(":")[0]]))
            statefile.write_text(json.dumps(s, indent=2))

        state([spec])
        try:
            run(spec)
        except (ValueError, OSError, KeyError, RuntimeError, http.client.HTTPException, ora.RavenError) as e:
            with open("FAILURES.md", "a") as f:
                print(spec, repr(e), file=f)
            print(spec, repr(e), flush=True)
            if "guard " in str(e):
                raise
            guard(sample(), original)
        finally:
            state([])
        time.sleep(2)
