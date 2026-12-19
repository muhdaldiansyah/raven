"""Freeze and run the matched direction-note diagnostic without changing Raven."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import platform
import random
import secrets
import subprocess
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
DU = HERE.parent.parent
sys.path.insert(0, str(DU / "representation"))
import diagnostic
import study
from raven.engine.profiles import DEFAULT_BASE

NOTES = {
    "control": "For every change column, the signed change compares the reported weekly average with the average for the comparison week named in that column.",
    "treatment": "For every change column, the signed change equals the reported weekly average minus the average for the comparison week named in that column.",
}
PREFIX = "\n\nTable convention (diagnostic note): "
CASES = ("prior", "bonds")
PROFILE = replace(DEFAULT_BASE, args=("--ctx-checkpoints", "4", "--device", "none",
                                      "--n-gpu-layers", "0", "--no-op-offload", "--spec-type", "none"))
FROZEN = ("rubric.md", "experiment.py", "inputs.json")


def digest(path):
    return study.run.digest(path)


def save(name, data):
    study.save(HERE / name, data)


def freeze():
    original = study.load("config.json")
    version = subprocess.check_output([str(study.ROOT / "bin/llama/llama-server"), "--version"],
                                      stderr=subprocess.STDOUT, text=True).strip()
    assert "build 13041, commit 56354d960" in version
    checkpoint = digest(study.ROOT / "models" / study.run.MODEL_FILE)
    assert checkpoint == original["checkpoint_sha256"]
    assert study.verify() == original["pdfs"]
    assert study.OPTIONS == original["settings"] and study.run.SYSTEM == original["system"]
    table = diagnostic.transform(study.load("evidence.json")["custody"])
    pairs = [(case, i) for case in CASES for i in (1, 2, 3)]
    rng = random.Random(20261219)
    rng.shuffle(pairs)
    first = ["control"] * 3 + ["treatment"] * 3
    rng.shuffle(first)
    plan = []
    for (case, wording), first_arm in zip(pairs, first, strict=True):
        base = diagnostic.request(case, wording, "frozen-alias", True)["messages"]
        assert base[1]["content"].endswith(table)
        for arm in (first_arm, next(name for name in NOTES if name != first_arm)):
            messages = [base[0], dict(base[1], content=base[1]["content"] + PREFIX + NOTES[arm])]
            plan.append(dict(case=case, wording=wording, arm=arm, messages=messages))
    assert len(plan) == 12 and len({(r["case"], r["wording"], r["arm"]) for r in plan}) == 12
    save("inputs.json", dict(platform=platform.platform(), python=platform.python_version(),
                             runtime=version, backend="CPU; device none; 4 generation and batch threads",
                             commit=study.git("rev-parse", "HEAD"), checkpoint_sha256=checkpoint,
                             pdf_sha256=original["pdfs"]["fed2024"], settings=study.OPTIONS,
                             reasoning="off", speculation="off", context=PROFILE.context,
                             server_sha256=digest(study.ROOT / "bin/llama/llama-server"),
                             profile_args=PROFILE.args, randomization_seed=20261219, plan=plan))
    save("freeze.json", {name: digest(HERE / name) for name in FROZEN})
    for name in (*FROZEN, "freeze.json"):
        (HERE / name).chmod(0o444)


def run():
    assert json.loads((HERE / "freeze.json").read_text()) == {name: digest(HERE / name) for name in FROZEN}
    frozen = json.loads((HERE / "inputs.json").read_text())
    settings, plan = frozen["settings"], frozen["plan"]
    saved = {(r["case"], r["wording"]): r for r in map(json.loads, (diagnostic.HERE / "rows.jsonl").read_text().splitlines())
             if r["case"] in CASES}
    question = study.load("questions.json")
    blind = []
    with patch.object(study.run.server, "resolve", return_value=PROFILE):
        with study.run.runtime_for("llama.cpp", None, 4) as running:
            port, alias, child, _ = running.connection
            assert running.identity.runtime == "llama.cpp b13041"
            assert study.run.control._runtime_capabilities(port).context == frozen["context"]
            save("server.json", dict(identity=asdict(running.identity), pid=child.pid))
            traces = []
            for case, wording in saved:
                base = diagnostic.request(case, wording, alias, True)
                trace = study.positions(port, base, case)
                assert all(saved[case, wording][k] == value for k, value in trace.items()), (case, wording)
            for row in plan:
                body = dict(model=alias, **settings, messages=row["messages"])
                trace = study.positions(port, body, row["case"])
                count = study.run.count_input(port, "llama.cpp", body)
                assert count == trace["token_count"] and count + settings["max_tokens"] < frozen["context"]
                assert trace["landmarks"] == saved[row["case"], row["wording"]]["landmarks"]
                traces.append(trace)
            deltas = []
            for i in range(0, len(plan), 2):
                counts = {row["arm"]: trace["token_count"] for row, trace in zip(plan[i:i+2], traces[i:i+2], strict=True)}
                deltas.append(dict(case=plan[i]["case"], wording=plan[i]["wording"], **counts,
                                   delta=counts["treatment"] - counts["control"]))
            save("preflight.json", dict(base_prompts_matching_archive=len(saved), traces=traces, paired_counts=deltas))
            print(f"Frozen prompts verified. Six archived base traces matched. Pair token deltas: {[r['delta'] for r in deltas]}", flush=True)
            with (HERE / "attempts.jsonl").open("x") as attempts, (HERE / "generations.jsonl").open("x") as responses:
                for i, (row, trace) in enumerate(zip(plan, traces, strict=True), 1):
                    case, wording, arm = row["case"], row["wording"], row["arm"]
                    ticket = secrets.token_hex(6)
                    print(json.dumps(dict(index=i, ticket=ticket, attempt="started")), file=attempts, flush=True)
                    body = dict(model=alias, **settings, messages=row["messages"])
                    start = time.monotonic()
                    reply = study.run._stream_completion(port, alias, body, child_poll=child.poll,
                                                         timeout_seconds=running.profile.turn_seconds)
                    record = dict(ticket=ticket, case=case, wording=wording, arm=arm, **trace,
                                  finish=reply.finish, input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                                  seconds=round(time.monotonic() - start, 3), answer=reply.text)
                    print(json.dumps(record, ensure_ascii=False), file=responses, flush=True)
                    assert reply.finish in ("stop", "length") and not reply.tool_calls
                    assert reply.input_tokens == trace["token_count"] and reply.output_tokens is not None
                    blind.append(dict(ticket=ticket, case=case, wording=wording,
                                      question=question[case]["questions"][wording-1], answer=reply.text))
                    print(f"Completed {i}/12", flush=True)
    secrets.SystemRandom().shuffle(blind)
    save("blind.json", blind)
    print("Server stopped. Masked replies saved.", flush=True)


if __name__ == "__main__":
    {"freeze": freeze, "run": run}[sys.argv[1]]()
