"""Run from repo root with PYTHONPATH=. and a new JSONL output path."""
from contextlib import redirect_stdout, redirect_stderr
import io
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from time import monotonic
from unittest.mock import patch

from raven.agent import AuthorizationDecision, build_agent_session, loop
from raven.chat import turn
from raven.chat.session import ConversationSession
from raven.engine.stream import _stream_completion
from raven.models.manager import managed_models
from raven.models.registry import ModelSettings, _load_model_settings
from raven.tui import plain

HERE = Path(__file__).parent
PANELS = {"history": HERE.parent / "verified/tasks.tsv", "dev": HERE / "dev.tsv",
          "protected": HERE / "protected.tsv"}
FIXTURES = {
    "history": {"note.txt": "KITE", "notes.txt": "HAWK",
                "data.csv": "month,sales,cost\nJanuary,100,50\nJanuary,50,10\nFebruary,200,100\n"},
    "dev": {"badge.txt": "JUNIPER", "badges.txt": "PINE", "blue tag.txt": "VIOLET",
            "stock.csv": "month,units,waste\nJune,11,2\nMarch,9,3\nMarch,6,1\n"},
    "protected": {"tickets/key.txt": "ORCA", "tickets/keys.txt": "SEAL", "kartu utama.txt": "KENARI",
                  "kode.txt": "MERAH", "kode2.txt": "BIRU", "tag.txt": "size: M\ncolor: indigo",
                  "badge.txt": "SHALE", "badges.txt": "QUARTZ", "memo.txt": "arsip LAMA",
                  "ledger.csv": "zone,month,gross,fees\nWest,September,80,14\nEast,April,60,11\n"
                                "West,April,60,5\nEast,September,30,1\n"},
}
LIMIT = 192


def python_check(text, name):
    # Interpret only one arithmetic return. Never run model code.
    def value(node, x):
        match node:
            case ast.Name(id="x"):
                return x
            case ast.Constant(value=n) if type(n) is int and abs(n) <= 10:
                return n
            case ast.BinOp(left=a, op=op, right=b):
                l, r = value(a, x), value(b, x)
                if isinstance(op, ast.Add):
                    return l + r
                if isinstance(op, ast.Sub):
                    return l - r
                if isinstance(op, ast.Mult):
                    return l * r
                if isinstance(op, ast.Pow) and r in (2, 3) and abs(l) < 100:
                    return l ** r
        raise ValueError

    try:
        fn, = ast.parse(text.strip().removeprefix("```python").removesuffix("```").strip()).body
        if not isinstance(fn, ast.FunctionDef) or fn.name != name or ast.unparse(fn.args) != "x":
            return False
        stmt, = fn.body
        return (not fn.decorator_list and not fn.returns and isinstance(stmt, ast.Return)
                and all(value(stmt.value, x) == dict(inc=x+1, twice=x*2, square=x*x, triple=3*x, down=x-1,
                                                 shift=(x-4)*2, cube=x**3)[name]
                        for x in [-4, 0, 1, 7]))
    except (ValueError, SyntaxError, RecursionError):
        return False


def system(*cmd):
    return subprocess.getoutput(" ".join(cmd))


def measure(manager, folder, panel, index, task):
    category, lang, prompt, expected, *dest = task.split("\t")
    for name, data in FIXTURES[panel].items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(data)
    target = next(iter(dest), None)
    if panel == "history":
        target = {10: "out.txt", 30: "out.txt", 31: "note.txt", 37: "out.txt", 38: "out.txt"}.get(index)
    operations = []
    agent = build_agent_session(folder) if category in ("multi", "binding", "file", "csv") else None
    from raven.agent.registry import ToolRegistry
    dispatch = ToolRegistry.dispatch

    def observe(self, name, args, **kwargs):
        result, effect = dispatch(self, name, args, **kwargs)
        operations.append(dict(tool=name, args=args, status=effect.status, code=result.code, error=result.error,
                               path=effect.target_path, references=result.references, output=result.output[:512]))
        return result, effect

    manager.session.reset()
    port, alias, child, _ = manager.runtime
    calls, first, decisions, samples = [], [], [], []
    done = threading.Event()

    def sample():
        while not done.is_set():
            samples.append([int(n) for n in system("ps -o rss= -p", str(child.pid), str(os.getpid())).split()
                            if n.isdigit()])
            done.wait(.25)

    def authorize(request):
        ok = bool(target and request.tool_name in ("write_file", "edit_file")
                  and request.arguments.get("path") in (target, str(folder.resolve() / target)))
        decisions.append([request.tool_name, ok])
        return AuthorizationDecision(ok, "fixture only")

    def stream(*args, **kwargs):
        result = _stream_completion(*args, **kwargs)
        calls.append(dict(text=result.text, tokens=result.output_tokens, prompt=result.input_tokens,
                          finish=result.finish, tools=[[c.name, c.arguments] for c in result.tool_calls]))
        return result

    def generate(self, *args, **kwargs):
        nonlocal reply
        def seen(text):
            if text.strip() and not first:
                first.append(monotonic() - start)
        reply = original(self, *args, **dict(kwargs, on_text=seen))
        return reply

    original = plain.Foreground.generate
    reply = None
    worker = threading.Thread(target=sample, daemon=True)
    worker.start()
    start = monotonic()
    try:
        with patch.object(ToolRegistry, "dispatch", observe), patch.object(loop, "_stream_completion", stream), patch.object(turn, "_stream_completion", stream), \
                patch.object(plain.Foreground, "generate", generate), patch.object(plain, "_plain_authorize", authorize):
            status = plain._run_turn(port, alias, child, prompt, interactive=True, max_tokens=LIMIT,
                                     session=manager.session, manager=manager, agent=agent,
                                     cache_prompt=manager.profile.prompt_reuse, turn_seconds=manager.profile.turn_seconds)
    finally:
        seconds = monotonic() - start
        done.set()
        worker.join()
    answer = reply.text if reply else ""
    effects = [(e.tool_name, e.status) for e in getattr(reply, "effects", ())]
    drafts = [c["text"] for c in calls if not c["tools"]]
    content = (folder / target).read_text().strip() if target and (folder / target).is_file() else None

    def score(text):
        if target:
            return content == ("KITE" if expected == "copy" else expected) and (
                panel == "history" or any(t in ("write_file", "edit_file") and s == "ok" for t, s in effects))
        if category == "python":
            return python_check(text, expected)
        return bool(re.fullmatch(expected, text.strip(), re.I)
                    and (not agent or any(t in ("read_file", "query_csv") and s == "ok" for t, s in effects)))

    route = ("agent" if agent else "chat") if calls else ("tools" if operations else "direct")
    return dict(panel=panel, workspace=bool(agent), route=route, operations=operations,
                evidence={k: (v.value, v.label, v.parents) for k, v in agent.results.items()} if agent else {},
                id=index, category=category, lang=lang, answer=answer, content=content, status=status,
                initial=score(drafts[0]) if drafts and not target else None, passed=not status and score(answer),
                verification=getattr(reply, "check_outcome", ""), effects=effects, approvals=decisions,
                calls=calls, retries=max(0, len(drafts)-1), ttft=next(iter(first), None), seconds=seconds,
                tps=getattr(reply, "decode_tps", None), peak_kib=max(map(sum, samples), default=None),
                server_kib=max((s[-1] for s in samples if len(s)==2), default=None),
                swap=system("sysctl -n vm.swapusage"), thermal=system("pmset -g therm"))


def main():
    if _load_model_settings() != ModelSettings("Qwen3.5-4B-Q4_K_M.gguf"):
        raise SystemExit("Unexpected model settings")
    with Path(sys.argv[1]).open("x") as out:
        start = monotonic()
        with managed_models(session=ConversationSession(), max_tokens=LIMIT) as manager:
            manager.confirm_idle()
            print(json.dumps(dict(revision=system("git rev-parse HEAD"), runtime=str(manager.identity),
                                  context=manager.session.context_size, cache=manager.profile.prompt_reuse,
                                  startup=monotonic()-start, swap=system("sysctl -n vm.swapusage"))), file=out, flush=True)
            for panel in sys.argv[2:] or PANELS:
                for i, task in enumerate(PANELS[panel].read_text().splitlines(), 1):
                    with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        row = measure(manager, Path(folder), panel, i, task)
                        print(json.dumps(row), file=out, flush=True)
                    print(panel, i, flush=True)


if __name__ == "__main__":
    main()
