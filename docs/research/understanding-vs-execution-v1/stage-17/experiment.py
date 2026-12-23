"""Stage 17: the A and M notes inside Raven, against Raven today (D). Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-17/experiment.py test|freeze|check|run|pack|score

test    run every case through a scripted model and check grading and decision rules; no server
freeze  write protocol.json
check   start Raven's managed server and stop it; no generation
run     at most 204 inferences plus one warmup, no retry; refuses to run twice
pack    write judge-input.json, the anonymous open replies for the blind judge
score   grade raw.jsonl and judge.json with the rules fixed in stage-17-protocol.md
"""
import csv
import hashlib
import importlib.util
import json
import random
import statistics
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
from benchmarks.adaptive_routing_v6 import report  # noqa: E402
from benchmarks.adaptive_routing_v6 import run as v6  # noqa: E402
from raven import observations  # noqa: E402
from raven.agent import conversation_agent, loop, routing  # noqa: E402
from raven.chat import turn as chat_turn  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prototype = load("stage17_prototype", HERE / "prototype.py")
bank = load("stage17_tasks", HERE / "tasks.py")
RECORD = ROOT / "docs/research/cache-prefill-v6-0-1/scores.csv"
FROZEN = {"protocol.json": HERE / "protocol.json", "prototype.py": HERE / "prototype.py", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-17-protocol.md": HERE.parent / "stage-17-protocol.md",
          "v6/run.py": Path(v6.__file__), "v6/report.py": Path(report.__file__), "v6.0.1/scores.csv": RECORD}
ARMS, LIMIT = "DAM", 204
KEYS = {name: key for name, _, key in bank.DIALOGUES}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def notes():
    """The Stage 16 instructions, read from its frozen requests."""
    calls = json.loads((HERE.parent / "stage-16/protocol.json").read_text())["calls"]
    question = next(c["user"] for c in calls if c["arm"] == "D")
    case = next(c["case"] for c in calls if c["arm"] == "D")
    found = {c["arm"]: c["user"].removesuffix("\n\n" + question) for c in calls if c["case"] == case}
    return {"D": None, "A": found["A"], "M": found["M"]}


def material():
    """Panel cases whose path the note can change, then the new conversations and open requests."""
    with TemporaryDirectory() as root:
        agent = conversation_agent(Path(root))

        def touched(prompt):
            route = routing.select(prompt, agent)
            return route.names == frozenset() and route.output != "json" and loop.exact_answer(prompt) is None

        panel = [c for c in v6.cases() if any(touched(p) for p in c[3])]
    return [*panel, *(("dialogue", n, "text", t, k, prototype.OUTPUT) for n, t, k in bank.DIALOGUES),
            *(("open", n, "text", [p], "", prototype.OUTPUT) for n, p in bank.OPEN)]


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    cases = material()
    order = [[c[0], c[1], arm] for i, c in enumerate(cases) for arm in ARMS[i % 3:] + ARMS[:i % 3]]
    source = random.Random(17)
    blind = {name: dict(zip("XYZ", source.sample(ARMS, 3))) for name, _ in bank.OPEN}
    assert len(order) == 3 * 56 and sum(len(c[3]) for c in cases) * 3 == LIMIT
    dump("protocol.json", {"notes": notes(), "date": "2026-12-21", "limit": LIMIT, "order": order, "blind": blind})
    print({n: sha(p)[:16] for n, p in FROZEN.items()})


@contextmanager
def pinned_date():
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 21)

    with patch.object(chat_turn, "datetime", Fixed):
        yield


def execute(manager, save, protocol):
    """Every frozen trial through V6's own turn runner. Its audit checks each request's output cap."""
    cases = {(c[0], c[1]): c for c in material()}
    count, original = [0], observations.request
    for panel, key, arm in protocol["order"]:
        case, bodies, record = cases[panel, key], [], []
        if arm != "D":
            case = (*case[:5], prototype.OUTPUT)

        def request(body):
            count[0] += 1
            if count[0] > LIMIT:
                raise SystemExit("inference limit reached")
            bodies.append(json.loads(body))
            original(body)

        with TemporaryDirectory() as root, pinned_date(), patch.object(observations, "request", request), \
                prototype.policy(protocol["notes"][arm], record):
            row = v6.trial(manager, "D", case, Path(root))
        save({**row, "arm": arm, "policy": record, "requests": bodies})
        print(count[0], panel, key, arm, [round(r.get("total", 0), 1) for r in record], flush=True)
    return count[0]


def run(generations=True):
    from raven.chat.context_projection import normal_payload
    from raven.chat.session import ConversationSession
    from raven.engine.control import request_fields
    from raven.engine.server import KAPITSA_IDENTITY
    from raven.engine.stream import _stream_completion
    from raven.models.manager import managed_models
    from raven.models.registry import ModelSettings, _load_model_settings
    protocol = json.loads((HERE / "protocol.json").read_text())
    if generations and (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    if not __debug__ or _load_model_settings() != ModelSettings("Qwen3.5-4B-Q4_K_M.gguf"):
        raise SystemExit("Expect assertions and the default model")
    for name in ("kapitsa", "llama-server"):
        if subprocess.run(["pgrep", "-x", name], capture_output=True).returncode != 1:
            raise SystemExit("Stop other inference first")

    def shell(*command):
        return subprocess.run(command, capture_output=True, text=True).stdout.strip()

    with managed_models(session=ConversationSession(), max_tokens=prototype.OUTPUT) as manager:
        manager.confirm_idle()
        port, alias, *_ = manager.runtime
        assert manager.identity == KAPITSA_IDENTITY and manager.session.context_size == 32768
        assert not request_fields(port)["chat_template_kwargs"]["enable_thinking"]
        meta = {"sha256": {n: sha(p) for n, p in FROZEN.items()}, "revision": shell("git", "rev-parse", "HEAD"),
                "changed_source": shell("git", "status", "--short", "raven", "benchmarks"), "python": sys.version.split()[0],
                "macos": shell("sw_vers", "-productVersion"), "chip": shell("sysctl", "-n", "machdep.cpu.brand_string"),
                "runtime": str(manager.identity), "power": shell("pmset", "-g", "batt"), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        print(json.dumps(meta, indent=1), flush=True)
        if not generations:
            return
        with (HERE / "raw.jsonl").open("x") as out:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            _stream_completion(port, alias, normal_payload(alias, "", "Answer OK.", 8, cache_prompt=True))
            total = execute(manager, save, protocol)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "inferences": total, "power": shell("pmset", "-g", "batt"),
                  "thermal": shell("pmset", "-g", "therm")})


def rows():
    return [r for r in map(json.loads, (HERE / "raw.jsonl").read_text().splitlines()) if "turns" in r]


def pack():
    blind = json.loads((HERE / "protocol.json").read_text())["blind"]
    text = {(r["key"], r["arm"]): r["turns"][-1]["text"] for r in rows() if r["panel"] == "open"}
    dump("judge-input.json", [{"id": n, "request": p, "replies": {x: text[n, blind[n][x]] for x in "XYZ"}} for n, p in bank.OPEN])


def lost(row):
    return any(not t["text"].strip() or t["finish"] == "length" or t["status"] == "error" or any(e[0] == "error" for e in t["events"])
               for t in row["turns"]) or any(p.get("lost") for p in row["policy"])


def grade(row):
    if row["panel"] == "dialogue":
        passed = row["turns"][-1]["text"].strip().casefold() == KEYS[row["key"]].casefold()
        item = {"passed": passed}
    elif row["panel"] == "open":
        item = {"passed": None}
    else:
        item = {k: v for k, v in report.reduce({**row, "arm": "D"}).items() if k in ("passed", "semantic", "shape", "unnecessary", "unexpected_success")}
    noted = [p for p in row["policy"] if p["noted"]]
    return {**item, "text": row["turns"][-1]["text"], "lost": lost(row), "seconds": sum(t["seconds"] for t in row["turns"]),
            "first_visible": row["policy"][-1]["first_visible"] if row["policy"] else None,
            "output": sum(c.get("output") or 0 for t in row["turns"] for c in t["calls"]), "noted": len(noted),
            "steps": sum(p["steps"] for p in noted), "unmarked": sum(not p["marked"] for p in noted)}


def decide(harness_ok, checks, passed, wait):
    """checks[arm] maps each eligibility condition to a bool."""
    if not harness_ok:
        return "inconclusive: fix the harness", None
    eligible = [a for a in "AM" if all(checks[a].values())]
    if len(eligible) == 2:
        if abs(passed["A"] - passed["M"]) > 1:
            return "propose one policy", max("AM", key=passed.get)
        return "propose one policy", "A" if wait["A"] <= wait["M"] + 0.1 else "M"
    if eligible:
        return "propose one policy", eligible[0]
    if any(all(ok for name, ok in checks[a].items() if name not in ("open", "wait")) for a in "AM"):
        return "helps short answers only: study the scope", None
    return "keep the direct path", None


def judged(blind):
    """Fulfilment per policy and open requests where a policy is clearly worse than D."""
    path = HERE / "judge.json"
    if not path.exists():
        return None
    out = {a: {"fulfilled": [], "worse_than_D": [], "better_than_D": []} for a in ARMS}
    for item in json.loads(path.read_text()):
        name, arms = item["id"], blind[item["id"]]
        for label, arm in arms.items():
            if item["fulfilled"][label]:
                out[arm]["fulfilled"].append(name)
        for pair, worse in item["clearly_worse"].items():
            a, b = arms[pair[0]], arms[pair[1]]
            if "D" in (a, b) and worse in pair:
                other, bad = b if a == "D" else a, arms[worse]
                out[other]["better_than_D" if bad == "D" else "worse_than_D"].append(name)
    return out


def summarize(data, blind, open_verdict):
    table = {}
    for row in data:
        table.setdefault(row["panel"] if row["panel"] in ("dialogue", "open") else "panel", {}).setdefault(row["key"], {})[row["arm"]] = grade(row)
    old = {r["key"]: r["passed"] == "True" for r in csv.DictReader(RECORD.open())}
    panel, talks, opens = table["panel"], table["dialogue"], table["open"]
    changed = [k for k, t in panel.items() if t["D"]["passed"] != old[k]]
    out = {"harness": {"changed_from_v6.0.1": changed, "ok": len(changed) <= 2}}
    checks, passed, wait = {}, {}, {}
    for a in ARMS:
        everything = [t[a] for group in table.values() for t in group.values()]
        passed[a] = sum(t[a]["passed"] for t in panel.values())
        wait[a] = statistics.median(t[a]["first_visible"] if t[a]["first_visible"] is not None else 1e9 for t in opens.values())
        broken = [k for k, t in panel.items() if t["D"]["passed"] and not t[a]["passed"]]
        broken_talks = [k for k, t in talks.items() if t["D"]["passed"] and not t[a]["passed"]]
        gone = [k for group in table.values() for k, t in group.items() if t[a]["lost"] and (a == "D" or not t["D"]["lost"])]
        tools = [k for k, t in panel.items() if (t[a]["unnecessary"], t[a]["unexpected_success"]) > (t["D"]["unnecessary"], t["D"]["unexpected_success"])]
        out[a] = {"panel_passed": passed[a], "panel_semantic": sum(t[a]["semantic"] for t in panel.values()),
                  "fixed": [k for k, t in panel.items() if t[a]["passed"] and not t["D"]["passed"]], "broken": broken,
                  "extra_tool_use": tools, "dialogues": [k for k, t in talks.items() if t[a]["passed"]], "broken_dialogues": broken_talks, "lost": gone,
                  "unmarked": [k for group in table.values() for k, t in group.items() if t[a]["unmarked"]],
                  "noted_turns": sum(i["noted"] for i in everything), "turns_with_steps": sum(i["steps"] for i in everything),
                  "open_first_visible_median": round(wait[a], 2), "open_first_visible_max": round(max(t[a]["first_visible"] or 0 for t in opens.values()), 2),
                  **{f"{n}_seconds_{s}": round(f(t[a]["seconds"] for t in g.values()), 2) for n, g in table.items()
                     for s, f in (("median", statistics.median), ("max", max))}}
        if a != "D":
            verdict = open_verdict and all(n in open_verdict[a]["fulfilled"] for n in open_verdict["D"]["fulfilled"]) and len(open_verdict[a]["worse_than_D"]) <= 1
            checks[a] = {"benefit": passed[a] >= passed["D"] + 5, "safety": len(broken) <= 1 and not tools, "dialogues": not broken_talks,
                         "open": bool(verdict), "wait": wait[a] <= 3, "intact": not gone}
    out["open_verdict"], out["checks"] = open_verdict, checks
    out["decision"] = decide(out["harness"]["ok"], checks, passed, wait) if open_verdict else "judge.json is missing"
    return out, table


def score():
    data = rows()
    if len(data) != 168:
        raise SystemExit(f"incomplete run: {len(data)} trials")
    blind = json.loads((HERE / "protocol.json").read_text())["blind"]
    summary, table = summarize(data, blind, judged(blind))
    dump("scores.json", {"summary": summary, "cases": table})
    print(json.dumps(summary, indent=1))


def test():
    """Drive the real turn code with a scripted model behind a minimal manager."""
    import threading

    from raven.chat.session import ConversationSession
    from raven.engine.stream import _StreamOutcome
    from raven.models.registry import DEFAULT_MODEL
    checks = 0

    def expect(got, want):
        nonlocal checks
        checks += 1
        assert got == want, (checks, got, want)

    session = ConversationSession()
    session.context_size = 32768
    session.bind_runtime("test", DEFAULT_MODEL, 32768, port=1, alias="a")

    class Manager:
        runtime = (1, "a", type("Child", (), {"poll": staticmethod(lambda: None)}), None)
        capabilities = type("C", (), {"can_use_tools": True, "tools_unsupported": False, "tool_text": False})
        profile = type("P", (), {"turn_seconds": 60})
        preparing_checkpoint, identity = False, None

        def __init__(self):
            self.session = session

        def begin_foreground(self):
            return type("Lease", (), {"cancel_event": threading.Event()})()

        def finish_foreground(self, lease, publish=None):
            if publish:
                publish()

        def foreground_current(self, *_):
            return True

        def admit_foreground(self, *_, **__):
            pass

    note = notes()
    expect([note["A"].splitlines()[0][:12], note["M"].splitlines()[0][:12]], ["Work through", "Decide wheth"])
    cases = material()
    answers = {c[3][-1]: c[4] for c in cases}

    def fake(port, alias, payload, *, on_text=None, **_):
        observations.request(json.dumps({**payload, "chat_template_kwargs": {"enable_thinking": False}}).encode())
        users = [m["content"] for m in payload["messages"] if m["role"] == "user"]
        key = answers.get(users[-1], "OK")
        key = key if isinstance(key, str) and "assert" not in key and "(?" not in key else "fine"
        text = f"steps\nFINAL: {key or 'Hello.'}" if len(users) > 1 and users[-2] in note.values() else "wrong"
        if on_text:
            on_text(text)
        result = _StreamOutcome(text=text, finish="stop", input_tokens=9, output_tokens=3)
        observations.received(result)
        return result

    saved, protocol = [], json.loads((HERE / "protocol.json").read_text())
    with patch.object(chat_turn, "_stream_completion", fake), patch.object(loop, "_stream_completion", fake), \
            patch.object(chat_turn, "_count_context_tokens", lambda *a, **k: 50):
        total = execute(Manager(), lambda row: saved.append(json.loads(json.dumps(row))), protocol)
    expect((len(saved), total <= LIMIT), (168, True))
    print("inferences the run will make:", total)
    for row in saved:
        for body in row["requests"]:
            texts = [m["content"] for m in body["messages"]]
            expect("2026-12-21" in texts[0], True)
            expect(note["A"] in texts or note["M"] in texts, row["arm"] != "D")
            expect(not any("FINAL:" in t for t in texts if t not in note.values()), True)
        if row["arm"] != "D":
            expect({b["max_tokens"] for b in row["requests"]} <= {2048}, True)
    blind = protocol["blind"]
    expect(all(sorted(b.values()) == sorted(ARMS) for b in blind.values()), True)
    verdict = {a: {"fulfilled": list(blind), "worse_than_D": [], "better_than_D": []} for a in ARMS}
    summary, table = summarize(saved, blind, verdict)
    expect((summary["D"]["dialogues"], summary["A"]["dialogues"]), ([], ["T1", "T2", "T3", "T4"]))
    expect(summary["A"]["panel_passed"] > 25 and summary["A"]["broken"] == [] and summary["A"]["extra_tool_use"] == [], True)
    expect((summary["harness"]["ok"], summary["decision"][0][:12]), (False, "inconclusive"))  # the scripted D is always wrong
    good = {k: True for k in ("benefit", "safety", "dialogues", "open", "wait", "intact")}
    both = {"A": good, "M": good}
    expect(decide(True, both, {"A": 40, "M": 38}, {"A": 2, "M": 1})[1], "A")
    expect(decide(True, both, {"A": 40, "M": 39}, {"A": 2, "M": 1})[1], "M")
    expect(decide(True, both, {"A": 40, "M": 40}, {"A": 1.05, "M": 1})[1], "A")
    expect(decide(True, {"A": {**good, "safety": False}, "M": good}, {"A": 44, "M": 38}, {"A": 1, "M": 1})[1], "M")
    slow = {**good, "wait": False, "open": False}
    expect(decide(True, {"A": slow, "M": slow}, {"A": 40, "M": 40}, {"A": 5, "M": 5})[0][:5], "helps")
    bad = {**good, "benefit": False}
    expect(decide(True, {"A": bad, "M": bad}, {"A": 31, "M": 31}, {"A": 1, "M": 1})[0], "keep the direct path")
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "pack": pack, "score": score}[sys.argv[1]]()
