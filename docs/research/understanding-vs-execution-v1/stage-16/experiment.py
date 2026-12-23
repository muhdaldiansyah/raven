"""Stage 16: when should Raven reason? Direct (D), always (A), always briefly (B), model decides (M). Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-16/experiment.py test|freeze|check|run|score

test    check grading, eligibility and decision rules; no server
freeze  write protocol.json and keys.json
check   start the server and count rendered prompt tokens; no generation
run     exactly 64 generations, no retry; refuses to run twice
score   grade raw.jsonl with the rules fixed in stage-16-protocol.md
"""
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


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stage15 = load("stage15", HERE.parent / "stage-15/experiment.py")  # answer extraction, V6 grading and the system prompt
bank = load("stage16_tasks", HERE / "tasks.py")
stage12 = stage15.stage12
stage12.ROOT = type("Log", (), {"__truediv__": lambda *_: ROOT / "runs/stage-16-server.log"})()

FROZEN = {"protocol.json": HERE / "protocol.json", "keys.json": HERE / "keys.json", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-12/experiment.py": HERE.parent / "stage-12/experiment.py",
          "stage-15/experiment.py": HERE.parent / "stage-15/experiment.py", "stage-16-protocol.md": HERE.parent / "stage-16-protocol.md",
          "v6/report.py": Path(stage15.report.__file__)}
LIMIT = "If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.\n"
FINISH = "write a line that starts with FINAL: and give the final answer after it, exactly in the form requested."
NOTES = {
    "A": stage15.NOTE,
    "B": "Work through the request below before you answer. Write only the steps you need, each as short as possible.\n"
         + LIMIT + "When you are done, " + FINISH,
    "M": "Decide whether the request below needs working out. If it does, work through it before you answer, using as much "
         "space as you need. If it does not, answer at once.\n" + LIMIT + "In both cases, " + FINISH,
}
ARMS = "DABM"
WORK, SIMPLE = [c[0] for c in bank.WORK], [c[0] for c in bank.SIMPLE]
KEYS = {name: key for name, _, key, _ in bank.CASES}
stage15.CODE["W8"] = "codeW8"  # the V6 grader picks the code path by this prefix
for name, question, key, cap in bank.CASES:
    alias = stage15.CODE.get(name, name)
    stage15.report.CASES[alias] = ("new", alias, "code" if name in stage15.CODE else "text", [question], key, cap)


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    cases = [c for pair in zip(bank.WORK, bank.SIMPLE) for c in pair]
    calls = [{"case": name, "arm": arm, "max_tokens": cap if arm == "D" else 4096,
              "user": question if arm == "D" else f"{NOTES[arm]}\n\n{question}"}
             for i, (name, question, _, cap) in enumerate(cases) for arm in ARMS[i % 4:] + ARMS[:i % 4]]
    assert len(calls) == 64
    dump("protocol.json", {"system": stage15.SYSTEM, "thinking": False, "sampling": stage12.SAMPLING, "calls": calls})
    dump("keys.json", KEYS)
    print({n: stage12.sha(p.read_bytes())[:16] for n, p in FROZEN.items()})


def run(generations=True):
    protocol = json.loads((HERE / "protocol.json").read_text())
    if len(protocol["calls"]) != 64:
        raise SystemExit("not 64 calls")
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
        if not generations:
            print(json.dumps(meta, indent=1), server.rendered_tokens(protocol["calls"][0]["user"], False))
            return
        with (HERE / "raw.jsonl").open("x") as out, gzip.open(ROOT / "runs/stage-16-sse.gz", "xb") as archive:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            for index, call in enumerate(protocol["calls"], 1):
                if server.child.poll() is not None:
                    save({"aborted_before_call": index})
                    raise SystemExit("server exited")
                body = {"model": server.alias, **protocol["sampling"], "max_tokens": call["max_tokens"],
                        "messages": [{"role": "system", "content": protocol["system"]}, {"role": "user", "content": call["user"]}],
                        "chat_template_kwargs": {"enable_thinking": protocol["thinking"]}}
                archive.write(f"### {index} {call['case']} {call['arm']}\n".encode())
                row = stage12.generate(server, body, archive)
                save({"call": index, "case": call["case"], "arm": call["arm"], "request": body, **row,
                      "machine": stage12.machine(server.child.pid)})
                print(index, call["case"], call["arm"], row["finish"], row["seconds"], row.get("error", ""), flush=True)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def steps_written(text):
    """Visible text before the first FINAL: line. It says nothing about internal processing."""
    return bool(re.split(r"(?m)^[ \t>#]*[*_]*FINAL[ \t]*[*_]*[ \t]*:", text)[0].strip())


def decide(passed, seconds):
    """passed[arm] is a set of cases, seconds[arm] the mean time over all 16."""
    work = {a: len(passed[a] & set(WORK)) for a in ARMS}
    checks = {a: {"accuracy": work[a] >= 6 and work[a] >= work["A"] - 1, "safety": not passed["D"] - passed[a],
                  "benefit": len(passed[a]) >= len(passed["D"]) + 2} for a in "ABM"}
    eligible = [a for a in "ABM" if all(checks[a].values())]
    out = {"checks": checks, "eligible": eligible, "chosen": None,
           "efficient": [a for a in eligible if a != "A" and seconds[a] <= 0.7 * seconds["A"]]}
    if len(passed["D"]) >= 15:
        return {**out, "direction": "inconclusive: benefit impossible"}
    if eligible:
        fastest = min(seconds[a] for a in eligible)
        out["chosen"] = next(a for a in eligible if seconds[a] <= 1.1 * fastest)
        return {**out, "direction": "integration test"}
    if any(c["accuracy"] and c["benefit"] for c in checks.values()):
        return {**out, "direction": "study the breakage first"}
    return {**out, "direction": "keep the direct path"}


def score():
    rows = [r for r in map(json.loads, (HERE / "raw.jsonl").read_text().splitlines()) if "call" in r]
    table = {c: {} for c in KEYS}
    for row in rows:
        text = row["content"].strip() if row["arm"] == "D" else stage15.final(row["content"])
        table[row["case"]][row["arm"]] = {
            **stage15.assess(row["case"], text, row["finish"]), "finish": row["finish"], "error": row.get("error"),
            "steps": row["arm"] != "D" and steps_written(row["content"]),
            "output": (row["usage"] or {}).get("completion_tokens"), "seconds": row["seconds"]}
    summary = {"calls": len(rows), "errors": sum(bool(r.get("error")) for r in rows)}
    if len(rows) == 64:
        passed = {a: {c for c in KEYS if table[c][a]["passed"]} for a in ARMS}
        for a in ARMS:
            summary[a] = {"passed": len(passed[a]), "broken": sorted(passed["D"] - passed[a]), "fixed": sorted(passed[a] - passed["D"]),
                          "no_final": [c for c in KEYS if table[c][a]["answer"] is None],
                          "truncated": [c for c in KEYS if table[c][a]["finish"] == "length"]}
            for group, cases in (("all", list(KEYS)), ("work", WORK), ("simple", SIMPLE)):
                items = [table[c][a] for c in cases]
                summary[a][group] = {"passed": sum(i["passed"] for i in items), "semantic": sum(i["semantic"] for i in items),
                                     "steps": sum(i["steps"] for i in items),
                                     "mean_s": round(statistics.mean(i["seconds"] for i in items), 2),
                                     "median_s": round(statistics.median(i["seconds"] for i in items), 2),
                                     "max_s": round(max(i["seconds"] for i in items), 2),
                                     "median_tokens": statistics.median(i["output"] for i in items)}
        summary["decision"] = decide(passed, {a: statistics.mean(table[c][a]["seconds"] for c in KEYS) for a in ARMS})
    dump("scores.json", {"summary": summary, "cases": table})
    print(json.dumps(summary, indent=1))
    for case, arms in table.items():
        print(case, KEYS[case][:12], *(f"| {a} {str(arms[a]['answer'])[:28]!r} {'ok' if arms[a]['passed'] else 'X'} {arms[a]['output']}t "
              f"{arms[a]['seconds']:.1f}s" for a in ARMS if a in arms))


def test():
    checks = 0

    def expect(got, want):
        nonlocal checks
        checks += 1
        assert got == want, (checks, got, want)

    for name, key in KEYS.items():
        if name != "W8":
            expect([stage15.assess(name, key, "stop")[k] for k in ("passed", "semantic", "strict_format")], [True] * 3)
            expect(stage15.assess(name, "zzz", "stop")["semantic"], False)
    good = "def hitung_vokal(s):\n    return sum(c in 'aiueo' for c in s.lower())"
    expect(stage15.assess("W8", good, "stop")["passed"], True)
    expect(stage15.assess("W8", f"```python\n{good}\n```", "stop")["passed"], True)
    expect(stage15.assess("W8", good.replace(".lower()", ""), "stop")["passed"], False)
    expect(stage15.assess("W8", KEYS["W8"], "stop")["passed"], False)  # must not be compared as text
    expect([steps_written(t) for t in ("FINAL: 4", "**FINAL:** 4", "a\nFINAL: 4", "4", "")], [False, False, True, True, False])
    simple, both, t = set(SIMPLE), set(KEYS), dict(D=.4, A=5, B=2, M=3)
    d = decide(dict(D=simple, A=both, B=both, M=both), t)
    expect((d["direction"], d["chosen"], d["efficient"]), ("integration test", "B", ["B", "M"]))
    d = decide(dict(D=simple, A=both, B=both - {"Z5"}, M=both), {**t, "M": 4.8})
    expect((d["eligible"], d["chosen"], d["efficient"]), (["A", "M"], "A", []))
    d = decide(dict(D=simple, A=both - {"Z1"}, B=both - {"Z1"}, M=both - {"Z1"}), t)
    expect(d["direction"], "study the breakage first")
    weak = simple | {"W1", "W2"}
    expect(decide(dict(D=simple, A=weak, B=weak, M=weak), t)["direction"], "keep the direct path")
    expect(decide(dict(D=both - {"W1"}, A=both, B=both, M=both), t)["direction"][:12], "inconclusive")
    expect(decide(dict(D=both - {"W1", "W2"}, A=both, B=both, M=both), t)["direction"], "integration test")
    text = (HERE.parent / "stage-16-protocol.md").read_text()
    expect(all(n in text for n in NOTES.values()), True)
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "score": score}[sys.argv[1]]()
