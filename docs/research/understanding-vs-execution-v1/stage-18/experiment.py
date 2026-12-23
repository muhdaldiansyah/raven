"""Stage 18: hidden reasoning only for limited answers, by one note (S) or a YES/NO question (R), against Raven today (D).

  python3 -B docs/research/understanding-vs-execution-v1/stage-18/experiment.py test|freeze|check|run|pack|score

test    run every case through a scripted model and check grading and decision rules; no server
freeze  write protocol.json
check   start Raven's managed server and stop it; no generation
run     at most 312 inferences plus one warmup, no retry of a trial; refuses to run twice
pack    write judge-input.json, the anonymous open replies for the blind judge
score   grade raw.jsonl and judge.json with the rules fixed in stage-18-protocol.md

Run from the Raven checkout.
"""
import importlib.util
import json
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


base = load("stage17_experiment", HERE.parent / "stage-17/experiment.py")  # date pin, V6 runner, grading helpers
prototype = load("stage18_prototype", HERE / "prototype.py")
bank = load("stage18_tasks", HERE / "tasks.py")
from raven import observations  # noqa: E402
from raven.agent import loop  # noqa: E402
from raven.chat import turn as chat_turn  # noqa: E402

v6, report, sha = base.v6, base.report, base.sha
STAGE17 = HERE.parent / "stage-17"
FROZEN = {"protocol.json": HERE / "protocol.json", "prototype.py": HERE / "prototype.py", "tasks.py": HERE / "tasks.py",
          "experiment.py": Path(__file__).resolve(), "stage-18-protocol.md": HERE.parent / "stage-18-protocol.md",
          "stage-17/prototype.py": STAGE17 / "prototype.py", "stage-17/experiment.py": STAGE17 / "experiment.py",
          "stage-17/scores.json": STAGE17 / "scores.json", "v6/run.py": Path(v6.__file__), "v6/report.py": Path(report.__file__)}
ARMS, LIMIT, CAP = "DSR", 312, 2048
ALIAS = {"G10": "codeG10"}  # the V6 grader picks the code path by this prefix
for name, question, key in bank.LIMITED:
    alias = ALIAS.get(name, name)
    report.CASES[alias] = ("new", alias, "code" if name in ALIAS else "text", [question], key, CAP)
MIXED_KEYS = {name: key for name, _, _, key in bank.MIXED}
LABELS = {**{n: [True] for n, *_ in bank.LIMITED}, **{n: [False] for n, _ in bank.OPEN}, **{n: list(f) for n, _, f, _ in bank.MIXED}}


def material():
    """(panel, key, kind, prompts, oracle, cap) for every case, V6 style."""
    panel = [(*c[:5], CAP) for c in base.material() if c[0] not in ("dialogue", "open")]
    return [*panel, *(("limited", n, "text", [q], k, CAP) for n, q, k in bank.LIMITED), *(("open", n, "text", [q], "", CAP) for n, q in bank.OPEN),
            *(("mixed", n, "text", t, k, CAP) for n, t, _, k in bank.MIXED)]


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def freeze():
    if (HERE / "raw.jsonl").exists():
        raise SystemExit("already run")
    order = []
    for i, case in enumerate(material()):
        arms = ARMS if case[0] in ("limited", "open", "mixed") else "SR"
        order += [[case[0], case[1], arm] for arm in arms[i % len(arms):] + arms[:i % len(arms)]]
    source = random.Random(18)
    blind = {name: dict(zip("XYZ", source.sample(ARMS, 3))) for name, _ in bank.OPEN}
    assert len(order) == 44 * 2 + 24 * 3
    dump("protocol.json", {"notes": {"S": prototype.SCOPED_NOTE, "ask": prototype.ASK_NOTE, "work": prototype.WORK_NOTE},
                           "date": "2026-12-21", "limit": LIMIT, "order": order, "blind": blind})
    print({n: sha(p)[:16] for n, p in FROZEN.items()})


def execute(manager, save, protocol):
    """Every frozen trial through V6's own turn runner. Its audit checks each request's cap, seed, temperature and thinking."""
    cases = {(c[0], c[1]): c for c in material()}
    count, original = [0], observations.request
    for panel, key, arm in protocol["order"]:
        bodies, record = [], []

        def request(body):
            count[0] += 1
            if count[0] > protocol["limit"]:
                raise SystemExit("inference limit reached")
            bodies.append(json.loads(body))
            original(body)

        with TemporaryDirectory() as root, base.pinned_date(), patch.object(observations, "request", request), prototype.policy(arm, record):
            row = v6.trial(manager, "D", cases[panel, key], Path(root))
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

    with managed_models(session=ConversationSession(), max_tokens=CAP) as manager:
        manager.confirm_idle()
        port, alias, *_ = manager.runtime
        assert manager.identity == KAPITSA_IDENTITY and manager.session.context_size == 32768
        assert not request_fields(port)["chat_template_kwargs"]["enable_thinking"]
        meta = {"sha256": {n: sha(p) for n, p in FROZEN.items()}, "revision": shell("git", "rev-parse", "HEAD"),
                "changed_source": shell("git", "status", "--short", "raven", "benchmarks"), "python": sys.version.split()[0],
                "macos": shell("sw_vers", "-productVersion"), "chip": shell("sysctl", "-n", "machdep.cpu.brand_string"),
                "runtime": str(manager.identity), "power": shell("pmset", "-g", "batt"), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        before = json.loads((STAGE17 / "raw.jsonl").open().readline())["meta"]  # its direct replies are reused for the panel
        same = all(meta[k] == before[k] for k in ("revision", "changed_source", "python", "macos", "chip", "runtime"))
        same = same and all(meta["sha256"][n] == before["sha256"][n] for n in ("v6/run.py", "v6/report.py"))
        print(json.dumps(meta, indent=1), "same setup as Stage 17:", same, flush=True)
        if not same:
            raise SystemExit("Stage 17's direct replies cannot be reused")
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


def grade(row):
    last = row["turns"][-1]
    if row["panel"] == "mixed":
        item = {"passed": last["text"].strip().casefold() == MIXED_KEYS[row["key"]].casefold()}
    elif row["panel"] == "limited":
        passed, semantic, _ = report.assess({"key": ALIAS.get(row["key"], row["key"])}, last)
        item = {"passed": bool(passed), "semantic": bool(semantic)}
    elif row["panel"] == "open":
        item = {"passed": None}
    else:
        item = {k: v for k, v in report.reduce({**row, "arm": "D"}).items() if k in ("passed", "semantic", "shape", "unnecessary", "unexpected_success")}
    return {**item, "text": last["text"], "lost": base.lost(row), "seconds": sum(t["seconds"] for t in row["turns"]),
            "first_visible": row["policy"][-1]["first_visible"] if row["policy"] else None,
            **{k: [p.get(k) for p in row["policy"]] for k in ("scoped", "worked", "decision", "marked", "steps", "fallback")}}


def judged(blind):
    """Fulfilment per policy and open requests where a policy is clearly worse or better than D."""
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
                out[b if a == "D" else a]["better_than_D" if arms[worse] == "D" else "worse_than_D"].append(name)
    return out


def decide(checks, new, direct_new):
    if direct_new >= 8:
        return "inconclusive: no room on unseen questions", None
    eligible = [a for a in "SR" if all(checks[a].values())]
    if len(eligible) == 2:
        return "propose one policy", "R" if new["R"] > new["S"] + 1 else "S"
    if eligible:
        return "propose one policy", eligible[0]
    failed = {a: {n for n, ok in checks[a].items() if not ok} for a in "SR"}
    if any(f == {"wait"} for f in failed.values()):
        return "scope works but costs too much: speed it up", None
    if any(f <= {"open", "wait"} for f in failed.values()):
        return "scope choice is not good enough: consider an explicit user choice", None
    return "keep the current path", None


def summarize(data, verdict):
    table = {}
    for row in data:
        group = row["panel"] if row["panel"] in ("limited", "open", "mixed") else "panel"
        table.setdefault(group, {}).setdefault(row["key"], {})[row["arm"]] = grade(row)
    old = json.loads((STAGE17 / "scores.json").read_text())["cases"]["panel"]
    for key, arms in table["panel"].items():
        arms["D"] = old[key]["D"]
    panel, limited, opens, mixed = (table[g] for g in ("panel", "limited", "open", "mixed"))
    assert len(panel) == 44 and set(panel) == set(old)

    def won(group, a):
        return [k for k, t in group.items() if t[a]["passed"]]

    def broken(group, a):
        return [k for k, t in group.items() if t["D"]["passed"] and not t[a]["passed"]]

    out, checks = {}, {}
    for a in ARMS:
        waits = [t[a]["first_visible"] if t[a]["first_visible"] is not None else 1e9 for t in opens.values()]
        gone = [k for g in table.values() for k, t in g.items() if t[a]["lost"] and (a == "D" or not t["D"]["lost"])]
        out[a] = {"panel": len(won(panel, a)), "limited": won(limited, a), "mixed": won(mixed, a), "lost": gone,
                  "open_first_visible_median": round(statistics.median(waits), 2), "open_first_visible_max": round(max(waits), 2),
                  **{f"{n}_seconds_{s}": round(f(t[a]["seconds"] for t in g.values()), 2) for n, g in table.items()
                     for s, f in (("median", statistics.median), ("max", max))}}
        if a == "D":
            continue
        tools = [k for k, t in panel.items() if (t[a]["unnecessary"], t[a]["unexpected_success"]) > (t["D"]["unnecessary"], t["D"]["unexpected_success"])]
        choice = [(k, i, LABELS[k][i], bool(w)) for g in (limited, opens, mixed) for k, t in g.items() for i, w in enumerate(t[a]["worked"])]
        turns = [(k, i) for g in table.values() for k, t in g.items() for i, f in enumerate(t[a]["fallback"]) if f]
        out[a].update({"panel_fixed": [k for k, t in panel.items() if t[a]["passed"] and not t["D"]["passed"]], "panel_broken": broken(panel, a),
                       "limited_broken": broken(limited, a), "mixed_broken": broken(mixed, a), "extra_tool_use": tools,
                       "scope": {"limited_worked": [sum(w for *_, want, w in choice if want), sum(want for *_, want, _ in choice)],
                                 "open_worked": [sum(w for *_, want, w in choice if not want), sum(not want for *_, want, _ in choice)],
                                 "wrong": [f"{k}.{i + 1}" for k, i, want, w in choice if want != w]},
                       "fallback": [f"{k}.{i + 1}" for k, i in turns],
                       "invalid": [k for g in table.values() for k, t in g.items() if "INVALID" in t[a]["decision"]],
                       "worked_without_steps": [k for g in table.values() for k, t in g.items() for w, s in zip(t[a]["worked"], t[a]["steps"]) if w and not s]})
        good = verdict and set(verdict["D"]["fulfilled"]) <= set(verdict[a]["fulfilled"]) and len(verdict[a]["worse_than_D"]) <= 1
        checks[a] = {"benefit_new": len(won(limited, a)) >= len(won(limited, "D")) + 3, "benefit_panel": len(won(panel, a)) >= len(won(panel, "D")) + 5,
                     "safety": len(broken(panel, a)) <= 1 and not broken(limited, a) and not tools, "mixed": not broken(mixed, a),
                     "open": bool(good), "wait": statistics.median(waits) <= 1.5, "intact": not gone}
    out.update(open_verdict=verdict, checks=checks)
    out["decision"] = decide(checks, {a: len(won(limited, a)) for a in "SR"}, len(won(limited, "D"))) if verdict else "judge.json is missing"
    return out, table


def score():
    data = rows()
    if len(data) != 160:
        raise SystemExit(f"incomplete run: {len(data)} trials")
    summary, table = summarize(data, judged(json.loads((HERE / "protocol.json").read_text())["blind"]))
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

    protocol = json.loads((HERE / "protocol.json").read_text())
    notes = protocol["notes"]
    answers = {c[3][-1]: c[4] for c in material()}
    answers[bank.LIMITED[9][1]] = "def is_leap(year): return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)"
    openings = {q for _, q in bank.OPEN} | {t[i] for _, t, flags, _ in bank.MIXED for i, limited in enumerate(flags) if not limited}
    forgetful = bank.LIMITED[1][1]  # the working reply to this one never states an answer

    def fake(port, alias, payload, *, on_text=None, **_):
        observations.request(json.dumps({**payload, "chat_template_kwargs": {"enable_thinking": False}}).encode())
        users = [m["content"] for m in payload["messages"] if m["role"] == "user"]
        asked, note = users[-1], users[-2] if len(users) > 1 and users[-2] in notes.values() else None
        key = answers.get(asked, "OK")
        key = key if isinstance(key, str) and "assert" not in key and "(?" not in key and key else "fine"
        if note == notes["ask"]:
            text = "NO" if asked in openings else "YES"
        elif note and asked not in openings:
            text = ("WORK:\n" if note == notes["S"] else "") + "secret steps" + ("" if asked == forgetful else f"\nFINAL: {key}")
        else:
            text = "today"
        for i in range(0, len(text), 3):
            if on_text:
                on_text(text[i:i + 3])
        result = _StreamOutcome(text=text, finish="stop", input_tokens=9, output_tokens=3)
        observations.received(result)
        return result

    saved = []
    with patch.object(chat_turn, "_stream_completion", fake), patch.object(loop, "_stream_completion", fake), \
            patch.object(chat_turn, "_count_context_tokens", lambda *a, **k: 50):
        total = execute(Manager(), lambda row: saved.append(json.loads(json.dumps(row))), protocol)
    expect((len(saved), total <= 274), (160, True))
    print("inferences the run will make without extra fallbacks:", total - 2)
    for row in saved:
        for body in row["requests"]:
            texts = [m["content"] for m in body["messages"]]
            expect(("2026-12-21" in texts[0], body["max_tokens"], any("secret" in t for t in texts)), (True, CAP, False))
            used = {n for n, note in notes.items() if note in texts}
            expect(used <= {"D": set(), "S": {"S"}, "R": {"ask", "work"}}[row["arm"]] and len(used) <= 1, True)
        expect(any("secret" in t["text"] for t in row["turns"]), False)
    good = {a: {"fulfilled": [n for n, _ in bank.OPEN], "worse_than_D": [], "better_than_D": []} for a in ARMS}
    summary, _ = summarize(saved, good)
    for a in "SR":
        expect((len(summary[a]["limited"]), summary[a]["mixed"], summary[a]["fallback"], summary[a]["scope"]["wrong"]),
               (9, ["V1", "V2", "V3", "V4"], ["G2.1"], []))
        expect((summary[a]["panel"] > 25, summary[a]["extra_tool_use"], summary[a]["invalid"], summary[a]["lost"]), (True, [], [], []))
        expect(summary[a]["scope"]["open_worked"], [0, 14])
    expect((summary["D"]["limited"], summary["D"]["panel"]), ([], 30))
    ok = {k: True for k in ("benefit_new", "benefit_panel", "safety", "mixed", "open", "wait", "intact")}

    def ruled(s, r, new=(9, 9), direct=3):
        return decide({"S": {**ok, **s}, "R": {**ok, **r}}, dict(zip("SR", new)), direct)

    expect([ruled({}, {})[1], ruled({}, {}, (8, 9))[1], ruled({}, {}, (7, 9))[1], ruled({"safety": False}, {})[1]], ["S", "S", "R", "R"])
    no = {"safety": False}
    expect([ruled(no, {"wait": False})[0][:11], ruled(no, {"wait": False, "open": False})[0][:12], ruled(no, no)[0], ruled({}, {}, direct=8)[0][:12]],
           ["scope works", "scope choice", "keep the current path", "inconclusive"])
    print(checks, "checks passed")


if __name__ == "__main__":
    {"test": test, "freeze": freeze, "check": lambda: run(False), "run": run, "pack": pack, "score": score}[sys.argv[1]]()
