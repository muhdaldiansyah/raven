from bench import sample, guard, model, sp, json, sys, lab

mode = sys.argv[1]
assert mode in ("stream", "stream_reverse", "bandwidth")
args = [lab / "profiles/bandwidth"] if mode == "bandwidth" else [lab / "profiles/stream", model.files[0]]
if mode == "stream_reverse":
    args.append("reverse")
with open("raw/" + mode + "_monitor.vm", "x") as log:
    s = sample()
    guard(s, s)
    print(json.dumps(s), file=log)
    with open("raw/ranges.txt") as f, open("raw/" + mode + ".csv", "x") as out:
        with sp.Popen(args, stdin=f, stdout=out) as p:
            try:
                while p.poll() is None:
                    t = sample()
                    print(json.dumps(t), file=log)
                    guard(t, s)
                    try:
                        p.wait(0.05)
                    except sp.TimeoutExpired:
                        pass
                assert p.returncode == 0
            finally:
                if p.poll() is None:
                    p.kill()
    print(json.dumps(sample()), file=log)
