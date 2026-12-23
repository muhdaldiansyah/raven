"""Stage 14: majority vote over five sampled free-reasoning answers. Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-14/experiment.py test|freeze|check|run|score

test    check parsing, voting and decision rules; no server
freeze  write protocol.json and keys.json
check   start the server and count rendered prompt tokens; no generation
run     at most 48 generations, no retry; stops after 8 if greedy already solves 7; refuses to run twice
score   grade raw.jsonl with the rules fixed in stage-14-protocol.md
"""
import gzip
import importlib.util
import json
import re
import statistics
import sys
import time
from collections import Counter
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
import tasks as bank  # noqa: E402

spec = importlib.util.spec_from_file_location("stage12", HERE.parent / "stage-12/experiment.py")
stage12 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage12)
# Stage 12's Server only uses ROOT for its log file. Keep that log untouched.
stage12.ROOT = type("Log", (), {"__truediv__": lambda *_: ROOT / "runs/stage-14-server.log"})()

FROZEN = {"protocol.json": HERE / "protocol.json", "keys.json": HERE / "keys.json", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-12/experiment.py": HERE.parent / "stage-12/experiment.py",
          "stage-14-protocol.md": HERE.parent / "stage-14-protocol.md"}
CASES = list(bank.QUESTIONS)
PROMPT = ("Solve the following problem. Reason freely, using as much space as you need, "
          "before you give the final result.\n\n"
          "Finish with the final answer alone on the last line, in this form:\nANSWER: your final answer\n\n")
GREEDY = dict(stage12.SAMPLING)
SAMPLED = {**GREEDY, "temperature": 0.7, "top_p": 0.8, "top_k": 20}
SEEDS = range(271829, 271834)


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def number(text):
    """The single number in a committed answer; None when there is none or more than one."""
    found = re.findall(r"-?\d+(?:[.,]\d+)*", text or "")
    if len(found) != 1:
        return None
    raw = found[0]
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+|-?\d{1,3}(,\d{3})+", raw):
        return float(re.sub(r"[.,]", "", raw))
    *whole, last = re.split(r"[.,]", raw)
    return float("".join(whole) + "." + last) if whole else float(raw)


def vote(values):
    """Most frequent valid value; ties go to the earliest sample. Returns (winner, votes, tied values)."""
    counts = Counter(v for v in values if v is not None)
    if not counts:
        return None, 0, []
    top = max(counts.values())
    tied = [v for v in counts if counts[v] == top]  # Counter keeps first-seen order
    return tied[0], top, tied


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    calls = [{"case": c, "arm": "G0", "sampling": GREEDY, "prompt": PROMPT + bank.QUESTIONS[c]} for c in CASES]
    calls += [{"case": c, "arm": f"S{i}", "sampling": {**SAMPLED, "seed": seed}, "prompt": PROMPT + bank.QUESTIONS[c]}
              for i, seed in enumerate(SEEDS, 1) for c in CASES]
    assert len(calls) == 48
    dump("protocol.json", {"thinking": False, "stop_after_greedy_if_correct_at_least": 7, "calls": calls})
    dump("keys.json", bank.keys())
    print({n: stage12.sha(p.read_bytes())[:16] for n, p in FROZEN.items()})


def run(generations=True):
    protocol = json.loads((HERE / "protocol.json").read_text())
    keys = json.loads((HERE / "keys.json").read_text())
    if len(protocol["calls"]) != 48:
        raise SystemExit("not 48 calls")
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
        counts = {c["case"]: server.rendered_tokens(c["prompt"], False) for c in protocol["calls"][:8]}
        if not generations:
            print(json.dumps(meta, indent=1), counts)
            return
        with (HERE / "raw.jsonl").open("x") as out, gzip.open(ROOT / "runs/stage-14-sse.gz", "xb") as archive:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            greedy = 0
            for index, call in enumerate(protocol["calls"], 1):
                if index == 9 and greedy >= protocol["stop_after_greedy_if_correct_at_least"]:
                    save({"stopped_after_greedy": greedy})
                    print("stopped: greedy solved", greedy)
                    break
                if server.child.poll() is not None:
                    save({"aborted_before_call": index})
                    raise SystemExit("server exited")
                body = {"model": server.alias, **call["sampling"],
                        "messages": [{"role": "user", "content": call["prompt"]}],
                        "chat_template_kwargs": {"enable_thinking": protocol["thinking"]}}
                archive.write(f"### {index} {call['case']} {call['arm']}\n".encode())
                row = stage12.generate(server, body, archive)
                greedy += call["arm"] == "G0" and number(stage12.committed(row["content"])) == keys[call["case"]]
                save({"call": index, "case": call["case"], "arm": call["arm"], "rendered_tokens": counts[call["case"]],
                      "request": body, **row, "machine": stage12.machine(server.child.pid)})
                print(index, call["case"], call["arm"], row["finish"], row["seconds"], row.get("error", ""), flush=True)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def judge(key, greedy, samples):
    """One task: every primary metric from its six committed values."""
    winner, votes, tied = vote(samples)
    wrong = Counter(v for v in samples if v is not None and v != key)
    triples = [vote(t)[0] == key for t in combinations(samples, 3)]
    return {"key": key, "greedy": greedy, "samples": samples, "G0": greedy == key,
            "S": sum(v == key for v in samples) / len(samples), "V5": winner == key, "oracle": key in samples,
            "winner": winner, "votes": votes, "tied": len(tied) > 1, "abstained": samples.count(None),
            "V5_random_tie": (key in tied) / len(tied) if tied else 0.0, "V3": sum(triples) / len(triples),
            "distinct_values": len(set(samples) - {None}), "top_wrong_votes": max(wrong.values(), default=0)}


def decide(g0, s, v5, oracle):
    """Direction rules of the protocol. oracle should be the procedure-supported count once reviewed."""
    selection = oracle - max(v5, g0) >= 2
    if v5 - g0 >= 2 and v5 - s >= 1 - 1e-9:
        return "replicate, then adaptive sampling" + (" (selection headroom too)" if selection else "")
    return "verification and candidate selection" if selection else "problem representation and reasoning; keep R"


def score():
    keys = json.loads((HERE / "keys.json").read_text())
    calls = [r for r in map(json.loads, (HERE / "raw.jsonl").read_text().splitlines()) if "call" in r]
    rows = {(r["case"], r["arm"]): r for r in calls}
    value = {k: number(stage12.committed(r["content"])) for k, r in rows.items()}
    if len(calls) < 48:
        print("stopped or incomplete after", len(calls), {c: value.get((c, "G0")) for c in CASES})
        return
    arms = [f"S{i}" for i in range(1, 6)]
    table = {c: judge(keys[c], value[c, "G0"], [value[c, a] for a in arms]) for c in CASES}
    for case, item in table.items():
        item["distinct_texts"] = len({rows[case, a]["content"] for a in arms})
        item["finish"] = {a: rows[case, a]["finish"] for a in ["G0", *arms]}
        item["output"] = {a: (rows[case, a]["usage"] or {}).get("completion_tokens") for a in ["G0", *arms]}
        item["seconds"] = {a: rows[case, a]["seconds"] for a in ["G0", *arms]}
    total = {k: round(sum(i[k] for i in table.values()), 3) for k in ("G0", "S", "V5", "oracle", "V5_random_tie", "V3")}
    costs = {n: {"output": sum(sum(i["output"][a] or 0 for a in group) for i in table.values()),
                 "seconds": round(sum(sum(i["seconds"][a] for a in group) for i in table.values())),
                 "median_output": statistics.median(i["output"][a] or 0 for i in table.values() for a in group)}
             for n, group in (("G0", ["G0"]), ("V5", arms))}
    summary = {"calls": len(calls), "errors": sum(bool(r.get("error")) for r in calls), "total": total,
               "V5_vs_G0": {"wins": [c for c in CASES if table[c]["V5"] and not table[c]["G0"]],
                            "losses": [c for c in CASES if table[c]["G0"] and not table[c]["V5"]]},
               "ties": [c for c in CASES if table[c]["tied"]], "abstentions": sum(i["abstained"] for i in table.values()),
               "single_vote_wins": [c for c in CASES if table[c]["votes"] == 1 and table[c]["V5"]],
               "repeated_wrong": [c for c in CASES if not table[c]["V5"] and table[c]["top_wrong_votes"] >= 3],
               "sampling_inactive": all(i["distinct_texts"] == 1 for i in table.values()), "cost": costs,
               "direction_before_procedure_review": decide(total["G0"], total["S"], total["V5"], total["oracle"])}
    dump("scores.json", {"summary": summary, "cases": table})
    print(json.dumps(summary, indent=1))
    for case, i in table.items():
        print(case, i["key"], "| G0", i["greedy"], "| samples", i["samples"], "| V5", i["winner"], i["V5"], "| oracle", i["oracle"])


def test():
    checks = 0

    def expect(got, want):
        nonlocal checks
        checks += 1
        assert got == want, (checks, got, want)

    for text, want in (("234", 234), ("234 printer", 234), ("Rp159.200", 159200), ("Rp 159,200", 159200), ("159200.0", 159200),
                       ("159.200,00", 159200), ("1.841 ribu rupiah", 1841), ("1841000", 1841000), ("6th", 6), ("57,0", 57),
                       ("-5", -5), ("57 or 58", None), ("ten", None), ("", None), (None, None), ("2.5", 2.5), ("Rp1.841.000", 1841000)):
        expect(number(text), want)
    for text, want in (("x\nANSWER: 5\nmore\n**ANSWER: 57**", 57), ("no line", None), ("ANSWER: $\\boxed{57}$", 57), ("ANSWER:", None)):
        expect(number(stage12.committed(text)), want)
    expect(vote([1, 2, 2, 1, 3]), (1, 2, [1, 2]))
    expect(vote([5, 4, 3, 2, 1])[0], 5)
    expect(vote([None, 7, None, 8, 8]), (8, 2, [8]))
    expect(vote([None] * 5), (None, 0, []))
    j = judge(9, 8, [8, 9, 8, 9, 7])
    expect((j["G0"], j["S"], j["V5"], j["oracle"], j["tied"], j["V5_random_tie"], j["top_wrong_votes"]), (False, .4, False, True, True, .5, 2))
    j = judge(9, 9, [None, None, None, None, 9])
    expect((j["V5"], j["votes"], j["abstained"]), (True, 1, 4))
    expect(judge(9, None, [None] * 5)["V5"], False)
    expect(judge(9, 9, [9] * 5)["V3"], 1)
    expect(decide(4, 3.6, 6, 7).startswith("replicate, then adaptive sampling"), True)
    expect(decide(4, 4, 5, 8), "verification and candidate selection")
    expect(decide(4, 5.4, 6, 6)[:7], "problem")
    expect(decide(5, 4, 5, 6)[:7], "problem")
    expect("headroom" in decide(4, 4, 6, 8), True)
    text = (HERE.parent / "stage-14-protocol.md").read_text()
    expect(PROMPT.rstrip("\n") in text, True)
    expect(all(f"| {c} |" in text and f"| {k} |" in text for c, k in bank.keys().items()), True)
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "score": score}[sys.argv[1]]()
