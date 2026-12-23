"""Stage 13: goal-relevance reasoning (G, B) and Python (A, B) against free reasoning (R). Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-13/experiment.py test|freeze|check|run|score

test    grade synthetic right and wrong replies; no server
freeze  write protocol.json and keys.json
check   start the server and count rendered prompt tokens; no generation
run     exactly 32 generations, no retry; refuses to run twice
score   grade raw.jsonl and apply the decision rules fixed in stage-13-protocol.md
"""
import gzip
import importlib.util
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
import tasks as bank  # noqa: E402

spec = importlib.util.spec_from_file_location("stage12", HERE.parent / "stage-12/experiment.py")
stage12 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage12)
# Stage 12's Server only uses ROOT for its log file. Keep that log untouched.
stage12.ROOT = type("Log", (), {"__truediv__": lambda *_: ROOT / "runs/stage-13-server.log"})()

WORKER = ROOT / "experiments/tetra/pyv2/worker.py"
FROZEN = {"protocol.json": HERE / "protocol.json", "keys.json": HERE / "keys.json", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-12/experiment.py": HERE.parent / "stage-12/experiment.py",
          "worker.py": WORKER, "stage-13-protocol.md": HERE.parent / "stage-13-protocol.md"}
CASES = [f"K{i}" for i in range(1, 9)]
ARMS = "RGAB"
OPENING = ("Solve the following problem. Reason freely, using as much space as you need, "
           "before you give the final result.")
GOAL = ("In your reasoning, first state exactly which quantity the question asks for. Then, for each event, decide "
        "whether it increases, decreases or does not change that quantity, and why.")
ANSWER = "Finish with the final answer alone on the last line, in this form:\nANSWER: your final answer"
PYTHON = ("Finish with one Python code block that defines this function and returns the final answer:\n{signature}\n"
          "The parameters are the quantities given in the problem. The function must stay correct when their values "
          "change, so compute the result from the parameters and do not copy numbers from the problem into the code.")


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def prompt(arm, task):
    parts = [OPENING] + [GOAL] * (arm in "GB") + [PYTHON.format(signature=task["signature"]) if arm in "AB" else ANSWER]
    return "\n\n".join([*parts, task["question"]])


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    tasks = bank.tasks()
    calls = [{"case": case, "arm": arm, "prompt": prompt(arm, tasks[case])}
             for i, case in enumerate(CASES) for arm in ARMS[i % 4:] + ARMS[:i % 4]]
    assert len(calls) == 32
    dump("protocol.json", {"sampling": stage12.SAMPLING, "thinking": False, "calls": calls})
    dump("keys.json", {c: {k: t[k] for k in ("inputs", "keys", "stress", "effect")} for c, t in tasks.items()})
    print({n: stage12.sha(p.read_bytes())[:16] for n, p in FROZEN.items()})


def run(generations=True):
    protocol = json.loads((HERE / "protocol.json").read_text())
    if len(protocol["calls"]) != 32:
        raise SystemExit("not 32 calls")
    if generations and (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    with stage12.Server() as server:
        meta = {"command": [part.replace(str(ROOT), ".") for part in server.command],
                "model": [{k: m[k] for k in ("id", "context_length", "slots")} for m in server.models["data"] if m["active"]],
                "python": sys.version.split()[0], "macos": stage12.shell("sw_vers", "-productVersion"),
                "chip": stage12.shell("sysctl", "-n", "machdep.cpu.brand_string"),
                "revision": stage12.shell("git", "rev-parse", "HEAD"),
                "sha256": {n: stage12.sha(p.read_bytes()) for n, p in FROZEN.items()},
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "machine": stage12.machine(server.child.pid)}
        counts = [server.rendered_tokens(c["prompt"], False) for c in protocol["calls"]]
        if not generations:
            print(json.dumps(meta, indent=1))
            for case in CASES:
                print(case, {c["arm"]: n for c, n in zip(protocol["calls"], counts) if c["case"] == case})
            return
        with (HERE / "raw.jsonl").open("x") as out, gzip.open(ROOT / "runs/stage-13-sse.gz", "xb") as archive:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            for number, (call, count) in enumerate(zip(protocol["calls"], counts), 1):
                if server.child.poll() is not None:
                    save({"aborted_before_call": number})
                    raise SystemExit("server exited")
                body = {"model": server.alias, **protocol["sampling"],
                        "messages": [{"role": "user", "content": call["prompt"]}],
                        "chat_template_kwargs": {"enable_thinking": protocol["thinking"]}}
                archive.write(f"### {number} {call['case']} {call['arm']}\n".encode())
                row = stage12.generate(server, body, archive)
                save({"call": number, "case": call["case"], "arm": call["arm"], "rendered_tokens": count,
                      "request": body, **row, "machine": stage12.machine(server.child.pid)})
                print(number, call["case"], call["arm"], row["finish"], row["seconds"], row.get("error", ""), flush=True)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def program(text):
    """The last closed fenced block that defines solve; never repaired."""
    blocks = re.findall(r"(?ms)^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", text)
    return next((b for b in reversed(blocks) if re.search(r"(?m)^\s*def\s+solve\s*\(", b)), None)


def execute(code, inputs):
    """Outputs of solve for every input, from the kernel-sandboxed worker. No key ever enters the sandbox."""
    tail = (f"\n\nimport json as _j, os as _o\n_r = []\nfor _v in {json.dumps(inputs)}:\n    try:\n        _x = solve(*_v)\n"
            "        _r.append(_x if type(_x) in (int, float) else 'type ' + type(_x).__name__)\n"
            "    except Exception as _e:\n        _r.append('error ' + repr(_e))\n"
            "_b = ('\\n@@RESULT ' + _j.dumps(_r) + '\\n').encode()\nwhile _b:\n    _b = _b[_o.write(1, _b):]\n")
    try:
        done = subprocess.run([sys.executable, "-I", "-S", "-B", str(WORKER)], input=(code + tail).encode(),
                              capture_output=True, timeout=10, cwd="/", env={})
    except subprocess.TimeoutExpired:
        return None, "timeout"
    if not done.stdout.startswith(b"locked\n"):
        raise SystemExit(f"sandbox failed: {done.stdout[:200]!r} {done.stderr[:200]!r}")
    found = re.findall(rb"(?m)^@@RESULT (.*)$", done.stdout)
    if done.returncode or not found:
        return None, {2: "syntax error", 3: "exception"}.get(done.returncode, f"exit {done.returncode}")
    return json.loads(found[-1]), None


def same(value, key):
    return type(value) in (int, float) and value == key


def grade(arm, content, finish, key):
    """key: this case's entry in keys.json."""
    base, cut = key["keys"][0], finish == "length"
    if arm in "RG":
        answer = stage12.committed(content)
        ok = stage12.correct(answer, str(base))
        last = (content.rstrip().splitlines() or [""])[-1]
        return {"answer": answer, "correct": ok, "strict": last == f"ANSWER: {base}",
                "failure": None if ok else "truncated" if cut else "wrong value" if answer else "no answer"}
    code = program(content)
    if code is None:
        return {"answer": None, "correct": False, "procedure": False, "failure": "truncated" if cut else "no function"}
    first, names = key["inputs"][0], list(key["effect"])
    bumped = [[x + (i == j) for j, x in enumerate(first)] for i in range(len(names))]
    stress = key["stress"]
    values, error = execute(code, [*key["inputs"], *(v for v, _ in stress), *bumped])
    if error:
        return {"answer": None, "correct": False, "procedure": False, "failure": f"code: {error}", "code": code}
    main, rest = values[:4], values[4:]
    random_ok = [same(v, k) for v, (_, k) in zip(rest, stress)]
    variants = [same(v, k) for v, k in zip(main, key["keys"])]
    wrong = {}
    for name, value in zip(names, rest[len(stress):]):
        change = value - main[0] if type(value) in (int, float) and type(main[0]) in (int, float) else None
        if change != key["effect"][name]:
            wrong[name] = {"got": change, "key": key["effect"][name]}
    return {"answer": main[0], "correct": variants[0], "variants": variants[1:], "random": sum(random_ok),
            "procedure": all(variants) and all(random_ok), "wrong_sensitivity": wrong, "code": code,
            "failure": None if variants[0] else "code: runtime" if isinstance(main[0], str) else "wrong value"}


def decide(right, procedure):
    """Decision rules of the protocol. right[arm] and procedure[arm] are sets of cases."""
    pairs = [CASES[i:i + 2] for i in range(0, 8, 2)]

    def contrast(sets, new, old):
        net = [sum((c in sets[new]) - (c in sets[old]) for c in pair) for pair in pairs]
        full = {a: sum(set(p) <= sets[a] for p in pairs) for a in (new, old)}
        return {"net": sum(net), "by_narrative": net, "gains": sorted(sets[new] - sets[old]),
                "losses": sorted(sets[old] - sets[new]), "pairs": full[new] - full[old],
                "interpretable": len(sets[old]) <= 6}

    out = {}
    for name, contrasts in (("goal", ("GR", "BA")), ("python", ("AR", "BG"))):
        found = {f"{n}-{o}": contrast(right, n, o) for n, o in contrasts}
        used = [c for c in found.values() if c["interpretable"]]
        net = sum(c["net"] for c in used)
        spread = sum(sum(c["by_narrative"][i] for c in used) > 0 for i in range(4))
        out[name] = {"contrasts": found, "met": bool(used) and net >= (3 if len(used) == 2 else 2)
                     and all(c["net"] >= 0 for c in used) and spread >= 2 and sum(c["pairs"] for c in used) >= 0}
    c = contrast(procedure, "B", "A")
    out["procedure"] = {"B-A": c, "met": c["net"] >= 2 and sum(n > 0 for n in c["by_narrative"]) >= 2}
    out["all_weak"] = all(len(right[a]) <= 3 for a in ARMS)
    return out


def score():
    keys = json.loads((HERE / "keys.json").read_text())
    rows = [json.loads(line) for line in (HERE / "raw.jsonl").read_text().splitlines()]
    calls, table = [r for r in rows if "call" in r], {c: {} for c in CASES}
    for row in calls:
        usage = row["usage"] or {}
        table[row["case"]][row["arm"]] = {
            **grade(row["arm"], row["content"], row["finish"], keys[row["case"]]), "finish": row["finish"],
            "input": usage.get("prompt_tokens"), "output": usage.get("completion_tokens"),
            "seconds": row["seconds"], "error": row.get("error")}
    right = {a: {c for c in CASES if table[c].get(a, {}).get("correct")} for a in ARMS}
    procedure = {a: {c for c in CASES if table[c].get(a, {}).get("procedure")} for a in "AB"}
    summary = {"calls": len(calls), "correct": {a: len(s) for a, s in right.items()},
               "procedure": {a: len(s) for a, s in procedure.items()},
               "complete_pairs": {a: sum({f"K{i}", f"K{i + 1}"} <= s for i in range(1, 9, 2)) for a, s in right.items()},
               "strict": {a: sum(table[c].get(a, {}).get("strict", False) for c in CASES) for a in "RG"},
               "decision": decide(right, procedure)}
    for arm in ARMS:
        items = [table[c][arm] for c in CASES if arm in table[c]]
        summary[arm] = {"errors": sum(bool(i["error"]) for i in items),
                        **{f"{k}_{n}": round(f([i[k] or 0 for i in items]), 1) for k in ("input", "output", "seconds")
                           for n, f in (("median", statistics.median), ("sum", sum), ("max", max))}}
    dump("scores.json", {"summary": summary, "cases": table})
    print(json.dumps(summary, indent=1))
    for case in CASES:
        print(case, keys[case]["keys"][0], *(f"| {a} {g['answer']!r} {'ok' if g['correct'] else g['failure']}"
              + (f" proc={g['procedure']}" if a in "AB" else "") for a in ARMS if (g := table[case].get(a))))


def test():
    tasks = bank.tasks()
    good = {"finance": ("cash + equipment - debt + income + sale_price - sold_book_value - expenses",
                        "cash + loan - purchase_cash + income - principal_paid + sale_price - expenses"),
            "generators": ("north + river + bought - destroyed - sold",
                           "river + customer_units + arrived - lent + consigned - returned - sold"),
            "servers": ("total - active - reserved - broken + finished - finished_broken + cancelled + repaired"
                        " - newly_reserved - failed", "active + started - finished"),
            "club": ("members + joined - left + rejoined",
                     "certified + joined_certified + newly_certified - left_certified - expired")}
    keys = json.loads(json.dumps(tasks))
    fence = "text\n```python\ndef {s}:\n    return {f}\n```\ndone"
    checks = 0

    def expect(condition):
        nonlocal checks
        checks += 1
        assert condition, checks

    for i, (name, formulas) in enumerate(good.items()):
        for j, formula in enumerate(formulas):
            case, other = f"K{2 * i + j + 1}", formulas[1 - j]
            sign, key = tasks[case]["signature"], keys[case]
            got = grade("A", fence.format(s=sign, f=formula), "stop", key)
            expect(got["correct"] and got["procedure"] and not got["wrong_sensitivity"] and got["random"] == 200)
            got = grade("B", fence.format(s=sign, f=other), "stop", key)
            expect(not got["correct"] and got["failure"] == "wrong value" and got["wrong_sensitivity"])
            got = grade("A", fence.format(s=sign, f=key["keys"][0]), "stop", key)  # hardcoded answer
            expect(got["correct"] and not got["procedure"] and not any(got["variants"]))
            expect(grade("R", f"x\n**ANSWER: {key['keys'][0]}**", "stop", key)["correct"])
            expect(grade("G", f"x\nANSWER: {key['keys'][0]}", "stop", key)["strict"])
            expect(grade("G", f"x\nANSWER: {key['keys'][0] + 1}", "stop", key)["failure"] == "wrong value")
    k3, sign = keys["K3"], tasks["K3"]["signature"]
    got = grade("A", fence.format(s=sign, f="north + river + abs(bought - destroyed) - sold"), "stop", k3)
    expect(got["correct"] and not got["procedure"])
    formula = good["club"][1].replace("- expired", "- min(expired, 3 * visitors)")  # only random inputs catch this
    got = grade("A", fence.format(s=tasks["K8"]["signature"], f=formula), "stop", keys["K8"])
    expect(got["correct"] and all(got["variants"]) and not got["procedure"])
    right = good["generators"][0]
    for text, finish, failure in (
            ("no code", "stop", "no function"), ("```python\ndef solve(north", "length", "truncated"),
            (fence.format(s=sign, f="north +"), "stop", "code: syntax error"),
            (fence.format(s=sign, f="nothing"), "stop", "code: runtime"),
            (fence.format(s=sign, f="open('/etc/hosts').read()"), "stop", "code: runtime"),
            (fence.format(s=sign, f=f"str({right})"), "stop", "code: runtime"),
            ("```python\ndef " + sign + ":\n    while True: pass\n```", "stop", None)):
        got = grade("A", text, finish, k3)
        expect(not got["correct"] and not got["procedure"] and (got["failure"] == failure if failure else "code" in got["failure"]))
    two = fence.format(s=sign, f="0") + "\n" + fence.format(s=sign, f=right) + "\n```python\nprint(1)\n```"
    expect(grade("A", two, "stop", k3)["procedure"])  # last block that defines solve wins
    noisy = fence.format(s=sign, f=right).replace("\n```\n", "\nprint(solve(*range(11)))\n```\n")
    expect(grade("A", noisy, "stop", k3)["procedure"])
    expect(grade("R", "ANSWER:", "stop", k3)["failure"] == "no answer")
    expect(grade("R", "cut", "length", k3)["failure"] == "truncated")

    every, some = set(CASES), {"K1", "K3", "K5", "K7"}
    d = decide(dict(R=every, G=every, A=some, B=every), dict(A=some, B=every))
    expect(not d["goal"]["contrasts"]["G-R"]["interpretable"] and d["goal"]["met"] and not d["python"]["met"])
    expect(d["procedure"]["met"])
    d = decide(dict(R=some, G=some | {"K2", "K4"}, A=some, B=some | {"K2"}), dict(A=some, B=some | {"K2"}))
    expect(d["goal"]["met"] and not d["python"]["met"] and not d["procedure"]["met"])
    d = decide(dict(R=some, G=some | {"K2", "K4", "K6", "K8"}, A=some, B=some - {"K1"}), dict(A=some, B=some))
    expect(not d["goal"]["met"])  # one negative contrast blocks the claim
    for index in range(1, 9, 2):  # both questions of a pair show the same signature
        expect(tasks[f"K{index}"]["signature"] == tasks[f"K{index + 1}"]["signature"])
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "score": score}[sys.argv[1]]()
