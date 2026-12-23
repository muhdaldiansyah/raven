"""Stage 15: reasoning before the final answer (R) against Raven's direct answer (D). Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-15/experiment.py test|freeze|check|run|score

test    check extraction, grading and decision rules; no server
freeze  write protocol.json and keys.json
check   start the server and match rendered prompt sizes with the V6.0.1 record; no generation
run     exactly 43 generations, no retry; refuses to run twice
score   grade raw.jsonl with the V6 grader and the rules fixed in stage-15-protocol.md
"""
import csv
import gzip
import importlib.util
import json
import re
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(ROOT)]
import tasks as bank  # noqa: E402
from benchmarks.adaptive_routing_v6 import report  # noqa: E402
from raven.chat.turn import _system_prompt  # noqa: E402

spec = importlib.util.spec_from_file_location("stage12", HERE.parent / "stage-12/experiment.py")
stage12 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage12)
# Stage 12's Server only uses ROOT for its log file. Keep that log untouched.
stage12.ROOT = type("Log", (), {"__truediv__": lambda *_: ROOT / "runs/stage-15-server.log"})()

RECORD = ROOT / "docs/research/cache-prefill-v6-0-1/scores.csv"
FROZEN = {"protocol.json": HERE / "protocol.json", "keys.json": HERE / "keys.json", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-12/experiment.py": HERE.parent / "stage-12/experiment.py",
          "stage-15-protocol.md": HERE.parent / "stage-15-protocol.md", "v6/report.py": Path(report.__file__), "v6.0.1/scores.csv": RECORD}
NOTE = ("Work through the request below before you answer. Reason freely, using as much space as you need.\n"
        "If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.\n"
        "When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested.")
SYSTEM = re.sub(r"Current date: \S+\.", "Current date: 2026-12-21.", _system_prompt(conversation=True))
CODE = {"N10": "debugN10"}  # the V6 grader picks the code path by this prefix
for name, question, key, cap in bank.NEW:
    alias = CODE.get(name, name)
    report.CASES[alias] = ("new", alias, "code" if name in CODE else "text", [question], key, cap)
FAILURES, CONTROLS, _, LOOKUP = bank.v6()
NEW = [n for n, *_ in bank.NEW]


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    calls = []

    def add(group, key, arm, question, cap):
        calls.append({"group": group, "case": key, "arm": arm, "max_tokens": cap if arm == "D" else 4096,
                      "user": question if arm == "D" else f"{NOTE}\n\n{question}"})

    for i, (key, question, _, cap) in enumerate(bank.NEW):
        for arm in "DR" if i % 2 == 0 else "RD":
            add("new", key, arm, question, cap)
    for group, cases in (("control", CONTROLS), ("failure", FAILURES)):
        for case in cases:
            add(group, case[1], "R", LOOKUP[case][3][0], None)
    assert len(calls) == 43
    dump("protocol.json", {"system": SYSTEM, "thinking": False, "sampling": stage12.SAMPLING, "calls": calls})
    dump("keys.json", {**{n: k for n, _, k, _ in bank.NEW}, **{c[1]: LOOKUP[c][4] for c in CONTROLS + FAILURES}})
    print({n: stage12.sha(p.read_bytes())[:16] for n, p in FROZEN.items()})


def record():
    return {(r["panel"], r["key"]): r for r in csv.DictReader(RECORD.open())}


def run(generations=True):
    protocol = json.loads((HERE / "protocol.json").read_text())
    if len(protocol["calls"]) != 43:
        raise SystemExit("not 43 calls")
    if generations and (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    with stage12.Server() as server:
        def messages(user):
            return [{"role": "system", "content": protocol["system"]}, {"role": "user", "content": user}]

        def size(user):
            return server.json("POST", "/v1/messages/count_tokens", {
                "model": server.alias, "system": protocol["system"], "messages": messages(user)[1:],
                "chat_template_kwargs": {"enable_thinking": False}})["input_tokens"]

        old = record()  # the direct replies of V6.0.1 are reused, so their prompts must be the same size
        sizes = {c[1]: (size(LOOKUP[c][3][0]), int(old[c]["input"])) for c in CONTROLS + FAILURES}
        if any(a != b for a, b in sizes.values()):
            raise SystemExit(f"prompt sizes differ from V6.0.1: {sizes}")
        meta = {"command": [part.replace(str(ROOT), ".") for part in server.command],
                "model": [{k: m[k] for k in ("id", "context_length", "slots")} for m in server.models["data"] if m["active"]],
                "python": sys.version.split()[0], "macos": stage12.shell("sw_vers", "-productVersion"),
                "chip": stage12.shell("sysctl", "-n", "machdep.cpu.brand_string"),
                "revision": stage12.shell("git", "rev-parse", "HEAD"),
                "sha256": {n: stage12.sha(p.read_bytes()) for n, p in FROZEN.items()}, "v601_prompt_sizes": sizes,
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "machine": stage12.machine(server.child.pid)}
        if not generations:
            print(json.dumps(meta, indent=1))
            return
        with (HERE / "raw.jsonl").open("x") as out, gzip.open(ROOT / "runs/stage-15-sse.gz", "xb") as archive:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            for index, call in enumerate(protocol["calls"], 1):
                if server.child.poll() is not None:
                    save({"aborted_before_call": index})
                    raise SystemExit("server exited")
                body = {"model": server.alias, **protocol["sampling"], "max_tokens": call["max_tokens"],
                        "messages": messages(call["user"]), "chat_template_kwargs": {"enable_thinking": protocol["thinking"]}}
                archive.write(f"### {index} {call['case']} {call['arm']}\n".encode())
                row = stage12.generate(server, body, archive)
                save({"call": index, "group": call["group"], "case": call["case"], "arm": call["arm"],
                      "request": body, **row, "machine": stage12.machine(server.child.pid)})
                print(index, call["case"], call["arm"], row["finish"], row["seconds"], row.get("error", ""), flush=True)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def final(text):
    """Everything after the last FINAL: marker; None if there is none. Markdown around the marker is dropped."""
    marks = list(re.finditer(r"(?m)^[ \t>#]*([*_]*)FINAL[ \t]*([*_]*)[ \t]*:[ \t]*([*_]*)", text))
    if not marks:
        return None
    mark, rest = marks[-1], text[marks[-1].end():].strip()
    if mark[1] and not mark[2] and not mark[3] and rest.endswith(mark[1]):
        rest = rest[:-len(mark[1])].strip()  # **FINAL: 4**
    return rest or None


def assess(case, text, finish):
    if text is None:
        return {"answer": None, "passed": False, "semantic": False, "strict_format": False}
    passed, semantic, shape = report.assess({"key": CODE.get(case, case)}, {"text": text, "finish": finish})
    if case == "N8":
        shape = bool(re.fullmatch(r"\d+(?:,\d+)+", text))
    return {"answer": text, "passed": bool(passed), "semantic": bool(semantic), "strict_format": bool(shape)}


def decide(direct, reasoned, control_broken):
    """direct and reasoned are sets of new cases passed; every control passed before."""
    net, broken = len(reasoned) - len(direct), len(direct - reasoned) + len(control_broken)
    if len(direct) >= 8:
        return "inconclusive: no room to improve"
    if net >= 3:
        return "design a reasoning mode" if not broken else "helps but breaks some: study when to use it"
    return "keep the direct path; go to Stage 14"


def score():
    rows = [r for r in map(json.loads, (HERE / "raw.jsonl").read_text().splitlines()) if "call" in r]
    old, table = record(), {}
    for case in CONTROLS + FAILURES:
        r = old[case]
        table[case[1]] = {"group": "control" if case in CONTROLS else "failure", "key": LOOKUP[case][4],
                          "D": {"passed": r["passed"] == "True", "semantic": r["semantic"] == "True",
                                "strict_format": r["shape"] == "True", "output": int(r["output"]), "seconds": float(r["seconds"])}}
    for row in rows:
        text = final(row["content"]) if row["arm"] == "R" else row["content"].strip()
        item = {**assess(row["case"], text, row["finish"]), "finish": row["finish"], "error": row.get("error"),
                "output": (row["usage"] or {}).get("completion_tokens"), "seconds": row["seconds"]}
        keys = {n: k for n, _, k, _ in bank.NEW}
        table.setdefault(row["case"], {"group": "new", "key": keys.get(row["case"])})[row["arm"]] = item
    groups = {g: [c for c, t in table.items() if t["group"] == g] for g in ("new", "control", "failure")}
    summary = {"calls": len(rows), "errors": sum(bool(r.get("error")) for r in rows)}
    for group, cases in groups.items():
        done = [c for c in cases if "R" in table[c] and "D" in table[c]]
        summary[group] = {"cases": len(done), **{f"{arm}_{k}": sum(table[c][arm][k] for c in done) for arm in "DR"
                                                 for k in ("passed", "semantic", "strict_format")},
                          "fixed": [c for c in done if table[c]["R"]["passed"] and not table[c]["D"]["passed"]],
                          "broken": [c for c in done if table[c]["D"]["passed"] and not table[c]["R"]["passed"]],
                          "no_final": [c for c in done if table[c]["R"]["answer"] is None],
                          "truncated": [c for c in done if table[c]["R"]["finish"] == "length"],
                          **{f"{arm}_{k}_{n}": round(f([table[c][arm][k] for c in done]), 2) for arm in "DR"
                             for k in ("output", "seconds") for n, f in (("median", statistics.median), ("sum", sum), ("max", max))}}
    won = {arm: {c for c in groups["new"] if table[c][arm]["passed"]} for arm in "DR"}
    summary["decision"] = decide(won["D"], won["R"], summary["control"]["broken"]) if len(rows) == 43 else "incomplete"
    dump("scores.json", {"summary": summary, "cases": table})
    print(json.dumps(summary, indent=1))
    for case, t in table.items():
        print(t["group"], case, repr(t["key"])[:40], *(f"| {a} {str(t[a].get('answer', ''))[:60]!r} {'ok' if t[a]['passed'] else 'X'}"
              f" {t[a]['output']}t {t[a]['seconds']:.1f}s" for a in "DR"))


def test():
    checks = 0

    def expect(got, want):
        nonlocal checks
        checks += 1
        assert got == want, (checks, got, want)

    for text, want in (("a\nFINAL: 4", "4"), ("a\nFINAL:\n4\n", "4"), ("**FINAL:** 4", "4"), ("**FINAL: 4**", "4"), ("**FINAL**: 4", "4"),
                       ("FINAL: 3\nwait\nFINAL: 4", "4"), ("the FINAL: 4", None), ("none", None), ("FINAL:", None),
                       ("FINAL:\n```python\nx=1\n```", "```python\nx=1\n```"), ("### FINAL: a-b", "a-b"), ("FINAL: `4`", "`4`")):
        expect(final(text), want)
    for name, _, key, _ in bank.NEW[:9]:
        expect([assess(name, key, "stop")[k] for k in ("passed", "semantic", "strict_format")], [True] * 3)
        expect(assess(name, f"The answer is {key}.", "stop")["passed"], False)
        expect(assess(name, "zzz", "stop")["semantic"], False)
        expect(assess(name, None, "stop")["passed"], False)
    good = ("def median(xs):\n    if not xs:\n        return None\n    s = sorted(xs)\n    m = len(s) // 2\n"
            "    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2")
    expect([assess("N10", good, "stop")[k] for k in ("passed", "strict_format")], [True, True])
    expect([assess("N10", f"```python\n{good}\n```", "stop")[k] for k in ("passed", "strict_format")], [True, False])
    expect(assess("N10", "def median(xs): return sorted(xs)[len(xs)//2]", "stop")["passed"], False)
    for case in CONTROLS + FAILURES:  # the shared V6 grader must accept a right answer for every old case
        key = LOOKUP[case][4]
        if LOOKUP[case][2] != "code":
            expect(assess(case[1], key, "stop")["passed"], True)
            expect(assess(case[1], "zzz", "stop")["passed"], False)
    expect(assess("debug1", "def avg(xs): return sum(xs)/len(xs) if xs else None", "stop")["passed"], True)
    expect(assess("debug3", "def last(xs): return xs[-1] if xs else None", "stop")["passed"], True)
    expect(assess("code4", "def odd_sum(xs): return sum(x for x in xs if x % 2)", "stop")["passed"], True)
    some, more = set(NEW[:4]), set(NEW[:7])
    expect(decide(some, more, []), "design a reasoning mode")
    expect(decide(some, more, ["id1"])[:5], "helps")
    expect(decide({"N9"} | set(NEW[:3]), more, [])[:5], "helps")
    expect(decide(some, set(NEW[:6]), [])[:4], "keep")
    expect(decide(set(NEW[:8]), set(NEW), [])[:12], "inconclusive")
    expect(NOTE in (HERE.parent / "stage-15-protocol.md").read_text(), True)
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "score": score}[sys.argv[1]]()
