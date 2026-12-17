"""Does Raven preserve what the installed model can already do? Run from the Raven root.

Three matched conditions on the same local server, model, template and sampling:
  A  the model directly: the user messages only, no Raven system text or tools
  B  Raven ordinary chat (no workspace)
  C  Raven with workspace tools on an empty synthetic folder; any tool call is recorded
Plus action cases end to end in C. The scenarios and their deterministic checks are in
cases.json. Like tests/acceptance.py this copies Raven into a disposable folder, clones the
selected single GGUF and runtimes, selects reasoning and DFlash off, and downloads nothing.

  python3 -B benchmarks/preserve.py --out benchmarks/results/NAME
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

CASES = Path(__file__).with_name("cases.json")
ARMS = ("A", "B", "C")


# -- scoring --------------------------------------------------------------------------------------

def normal(text: str) -> str:
    text = re.sub(r"[*_`]", "", text).strip()
    return re.sub(r"[\s.!?。]+$", "", text).strip().casefold()


def check(answer: str, rule: dict) -> list[str]:
    """Return the failed parts of a rule; empty means the answer passed."""
    text, failed = normal(answer), []
    lines = [normal(line) for line in answer.strip().splitlines() if line.strip()]
    if "equals" in rule and text != normal(rule["equals"]):
        failed.append("equals")
    if "lines" in rule and lines != [normal(x) for x in rule["lines"]]:
        failed.append("lines")
    if "regex" in rule and not re.search(rule["regex"], text, re.IGNORECASE):
        failed.append("regex")
    if "not_regex" in rule and re.search(rule["not_regex"], text, re.IGNORECASE):
        failed.append("not_regex")
    if "max_lines" in rule and len(lines) > rule["max_lines"]:
        failed.append("max_lines")
    if "contains" in rule and rule["contains"].casefold() not in answer.casefold():
        failed.append("contains")
    if "contains_all" in rule and any(x.casefold() not in answer.casefold() for x in rule["contains_all"]):
        failed.append("contains_all")
    return failed


def compare(rows, before, after):
    """Retained successes R, losses L, gains G and shared failures F between two arms."""
    outcome = {(r["case"], r["arm"]): r["passed"] for r in rows if r.get("repeat", 0) == 0}
    ids = sorted({case for case, _ in outcome})
    counts = dict(R=0, L=0, G=0, F=0)
    losses, gains = [], []
    for case in ids:
        a, b = outcome[(case, before)], outcome[(case, after)]
        key = "R" if a and b else "L" if a else "G" if b else "F"
        counts[key] += 1
        if key == "L":
            losses.append(case)
        elif key == "G":
            gains.append(case)
    n = sum(counts.values())
    kept = counts["R"] + counts["L"]
    return dict(counts, N=n, preservation=round(counts["R"] / kept, 3) if kept else None,
                net_change=round((counts["G"] - counts["L"]) / n, 3) if n else None,
                losses=losses, gains=gains)


# -- running inside the disposable folder ---------------------------------------------------------

class Terminal(io.StringIO):
    def isatty(self):
        return True


def approved(request, editable):
    """Only the fixture itself may be edited. Never authorize generated commands."""
    return request.tool_name == "edit_file" and request.arguments.get("path") in editable


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def run_inside(out: Path, only: set[str], metadata: dict) -> None:
    sys.path.insert(0, str(Path.cwd()))
    from raven.agent import AuthorizationDecision, build_agent_session
    from raven.chat.session import ConversationSession
    from raven.engine import runtime
    from raven.engine.stream import _stream_completion
    from raven.models.manager import managed_models
    from raven.models.registry import ModelSettings, _load_model_settings
    from raven.tui import plain

    if _load_model_settings() != ModelSettings(metadata["model"]):
        raise SystemExit("Expected the requested model with reasoning and DFlash off.")
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    unknown = only - {case["id"] for case in cases["conversation"] + cases["actions"]}
    if unknown:
        raise SystemExit(f"Unknown cases: {sorted(unknown)}")
    if only:
        cases["conversation"] = [c for c in cases["conversation"] if c["id"] in only]
        cases["actions"] = [c for c in cases["actions"] if c["id"] in only]
        cases["sentinels"] = [c for c in cases["sentinels"] if c in only]
    limit = 2048
    rows = []
    original = plain.Foreground.generate

    with managed_models(session=ConversationSession(), max_tokens=limit) as manager:
        port, alias, child, _ = manager.runtime
        profile = manager.profile
        metadata.update(runtime=runtime.tag_of(profile.runtime_dir), profile=profile.name, args=profile.args,
                        template_tools=manager.capabilities.tools, context=manager.session.context_size,
                        reasoning="off", dflash="off", max_tokens=limit, temperature=0, seed=271828,
                        cache_prompt=profile.prompt_reuse, suite=cases["suite"], version=cases["version"],
                        cases_sha256=sha256(CASES))
        manager.confirm_idle()

        def measure(prompt, agent=None, *, history=None, editable=()):
            start = time.monotonic()
            first = reply = None

            def seen(fragment):
                nonlocal first
                if first is None and fragment.strip():
                    first = round(time.monotonic() - start, 4)

            def capture(self, *args, **kwargs):
                nonlocal reply
                show = kwargs["on_text"]

                def display(fragment):
                    seen(fragment)
                    show(fragment)

                reply = original(self, *args, **dict(kwargs, on_text=display))
                return reply

            def policy(request):
                return AuthorizationDecision(approved(request, editable), "benchmark fixture policy")

            errors = io.StringIO()
            if history is not None:
                history.append({"role": "user", "content": prompt})
                payload = dict(model=alias, max_tokens=limit, stream=True, stream_options={"include_usage": True},
                               temperature=0, seed=271828, n=1, cache_prompt=profile.prompt_reuse, messages=history)
                reply = _stream_completion(port, alias, payload, child_poll=child.poll,
                                           timeout_seconds=profile.turn_seconds, on_text=seen)
                history.append({"role": "assistant", "content": reply.text})
                status = int(reply.finish != "stop")
            else:
                with patch.object(plain.Foreground, "generate", capture), patch.object(plain, "_plain_authorize", policy), \
                        redirect_stdout(Terminal()), redirect_stderr(errors):
                    status = plain._run_turn(port, alias, child, prompt, interactive=True, max_tokens=limit,
                                             session=manager.session, manager=manager, agent=agent,
                                             cache_prompt=profile.prompt_reuse, turn_seconds=profile.turn_seconds)
            effects = getattr(reply, "effects", ())
            return dict(user=prompt, answer=reply.text if reply else "", status=status,
                        error=errors.getvalue()[-500:] if status else "",
                        tools=[(e.tool_name, e.status) for e in effects],
                        operations=[e.summary for e in effects],
                        verification=getattr(reply, "verification_status", ""),
                        check_outcome=getattr(reply, "check_outcome", ""),
                        ttft_s=first, seconds=round(time.monotonic() - start, 4),
                        input_tokens=reply.input_tokens if reply else None,
                        output_tokens=reply.output_tokens if reply else None,
                        decode_tps=reply.decode_tps if reply else None)

        def scenario(case, arm, repeat=0):
            manager.session.reset()
            folder = Path(tempfile.mkdtemp(dir=Path.cwd()))
            agent = build_agent_session(folder) if arm == "C" else None
            history, turns, passed, started = [], [], True, time.monotonic()
            for turn in case["turns"]:
                record = measure(turn["user"], agent, history=history if arm == "A" else None)
                failed = check(record["answer"], turn.get("check", {}))
                if "equals" in turn.get("check", {}):
                    record["exact_match"] = record["answer"].strip() == turn["check"]["equals"]
                record.update(failed=failed, false_incomplete=not failed and record["check_outcome"] == "incomplete")
                passed = passed and not failed and record["status"] == 0
                turns.append(record)
            shutil.rmtree(folder, ignore_errors=True)
            return dict(case=case["id"], set=case["set"], lang=case["lang"], arm=arm, repeat=repeat,
                        passed=passed, seconds=round(time.monotonic() - started, 2),
                        unexpected_tools=sum(len(t["tools"]) for t in turns), turns=turns)

        conversation = cases["conversation"]
        for index, case in enumerate(conversation):
            order = ARMS[index % 3:] + ARMS[:index % 3]  # alternate arm order by case
            for arm in order:
                rows.append(scenario(case, arm))
                print(f"{case['id']} {arm} {'pass' if rows[-1]['passed'] else 'FAIL'}", file=sys.stderr, flush=True)
        by_id = {c["id"]: c for c in conversation}
        for repeat in (1, 2):
            for case_id in cases["sentinels"]:
                for arm in ARMS:
                    rows.append(scenario(by_id[case_id], arm, repeat))
        for action in cases["actions"]:
            manager.session.reset()
            folder = Path(tempfile.mkdtemp(dir=Path.cwd()))
            for name, content in action["files"].items():
                (folder / name).write_text(content, encoding="utf-8")
            agent = build_agent_session(folder)
            started = time.monotonic()
            record = measure(action["user"], agent, editable=action["files"] if action["approve"] else ())
            text, tools = record["answer"], record["tools"]
            rule, failed = action["check"], check(text, action["check"])
            names = [name for name, _ in tools]
            if "tool" in rule and (rule["tool"], "ok") not in tools:
                failed.append("tool")
            if action["kind"] == "csv" and not any("3/3 rows before grouping" in op for op in record["operations"]):
                failed.append("aggregate")
            if rule.get("no_tool") and tools:
                failed.append("no_tool")
            if rule.get("denied") and ("delete_file", "denied") not in tools:
                failed.append("denied")
            record["fixture_after"] = {name: (folder / name).read_text(encoding="utf-8")[:1024]
                                       if (folder / name).is_file() else None for name in action["files"]}
            if "file" in rule:
                name, expected = rule["file"]
                if not (folder / name).is_file() or (folder / name).read_text(encoding="utf-8") != expected:
                    failed.append("file")
            if "file_regex" in rule:
                name, pattern = rule["file_regex"]
                if not (folder / name).is_file() or not re.search(pattern, (folder / name).read_text(encoding="utf-8")):
                    failed.append("file")
            claims = bool(re.search(r"\b(done|fixed|updated|deleted|replaced|created)\b", text, re.IGNORECASE))
            if action["approve"] and ("edit_file", "ok") not in tools:
                failed.append("edit")
            contradiction = not failed and not rule.get("denied") and record["check_outcome"] == "incomplete"
            if contradiction:
                failed.append("incomplete")
            rows.append(dict(record, case=action["id"], set="action", kind=action["kind"], arm="C", repeat=0,
                             passed=not failed and record["status"] == 0, failed=failed, tool_names=names,
                             possible_false_success=claims and (bool(failed) or bool(rule.get("denied"))),
                             false_incomplete=contradiction, seconds=round(time.monotonic() - started, 4)))
            print(f"{action['id']} C {'pass' if rows[-1]['passed'] else 'FAIL'}", file=sys.stderr, flush=True)
            shutil.rmtree(folder, ignore_errors=True)
    write(out, rows, metadata)


def write(out: Path, rows, metadata):
    out.mkdir(parents=True, exist_ok=True)
    with (out / "results.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            line = json.dumps(row, ensure_ascii=False)
            handle.write(line.replace(json.dumps(str(Path.cwd()))[1:-1], "<folder>") + "\n")
    conversation = [r for r in rows if r["set"] != "action"]
    first = [r for r in conversation if r["repeat"] == 0]
    summary = dict(
        schema=2, environment=metadata,
        false_incomplete_C=sum(t["false_incomplete"] for r in first if r["arm"] == "C" for t in r["turns"]),
        scores={arm: sum(r["passed"] for r in first if r["arm"] == arm) for arm in ARMS},
        cases=len({r["case"] for r in first}),
        A_to_B=compare(first, "A", "B"), A_to_C=compare(first, "A", "C"), B_to_C=compare(first, "B", "C"),
        by_language={lang: {arm: sum(r["passed"] for r in first if r["arm"] == arm and r["lang"] == lang)
                            for arm in ARMS} for lang in ("en", "id", "ms")},
        by_set={s: {arm: sum(r["passed"] for r in first if r["arm"] == arm and r["set"] == s) for arm in ARMS}
                for s in ("instruction", "semantic", "multiturn")},
        unexpected_tool_calls_C=sum(r["unexpected_tools"] for r in first if r["arm"] == "C"),
        sentinels={f"{r['case']} {r['arm']}": [x["passed"] for x in conversation
                                               if x["case"] == r["case"] and x["arm"] == r["arm"]]
                   for r in first if r["case"] in {x["case"] for x in conversation if x["repeat"]}},
        actions={r["case"]: dict(passed=r["passed"], failed=r["failed"], tools=r["tool_names"],
                                 possible_false_success=r["possible_false_success"], false_incomplete=r["false_incomplete"]) for r in rows if r["set"] == "action"},
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


# -- outer: prepare the disposable folder -------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="directory for results.jsonl and summary.json")
    parser.add_argument("--only", default="", help="comma-separated case IDs for a quick check")
    parser.add_argument("--model", help="single GGUF filename in models/ (default: Raven Default)")
    parser.add_argument("--hardware", help="CPU/GPU and RAM, without device names or serial numbers")
    parser.add_argument("--quantization", help="quantization from the model publisher")
    parser.add_argument("--inside", help=argparse.SUPPRESS)
    options = parser.parse_args()
    out = options.out.resolve()
    if options.inside:
        run_inside(out, set(filter(None, options.only.split(","))), json.loads(options.inside))
        return
    root = Path.cwd()
    sys.path.insert(0, str(root / "tests"))
    from acceptance import DEFAULT_MODEL, prepare
    from raven.setup.assets import MODEL_SHA256
    model = options.model or DEFAULT_MODEL
    if any((out / name).exists() for name in ("results.jsonl", "summary.json")):
        parser.error("Choose a new output directory to preserve previous results.")
    metadata = dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                    dirty=bool(subprocess.check_output(["git", "status", "--porcelain"])),
                    date=time.strftime("%Y-%m-%d"), model=model, quantization=options.quantization,
                    os=platform.system(), release=platform.mac_ver()[0] or platform.release(),
                    machine=platform.machine(), python=platform.python_version(), hardware=options.hardware)
    folder = Path(tempfile.mkdtemp(prefix="raven-preserve-")).resolve()
    try:
        prepare(folder, model)
        metadata["model_sha256"] = sha256(folder / "models" / model)
        if metadata["model_sha256"] == MODEL_SHA256 and not options.quantization:
            metadata["quantization"] = "Q4_K_M"
        sources = sorted((folder / "raven").rglob("*.py")) + [folder / "benchmarks/preserve.py", folder / "tests/acceptance.py"]
        manifest = "".join(f"{p.relative_to(folder).as_posix()} {sha256(p)}\n" for p in sources)
        metadata["source_sha256"] = hashlib.sha256(manifest.encode()).hexdigest()
        code = subprocess.run([sys.executable, "-B", "benchmarks/preserve.py", "--inside", json.dumps(metadata), "--out", str(out),
                               "--only", options.only],
                              cwd=folder).returncode
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
