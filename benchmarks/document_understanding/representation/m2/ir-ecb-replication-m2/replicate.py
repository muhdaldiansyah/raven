"""Run one frozen ECB two-cell quote contrast on the pinned local M2 runtime."""
from dataclasses import asdict
import json
from pathlib import Path
import random
import secrets
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "ir-operand-quote-m2"
sys.path.insert(0, str(PREVIOUS))
import quote_probe as prior_run

study = prior_run.study
direction = prior_run.direction
digest = prior_run.digest
FROZEN = ("source.md", "rubric.md", "assets.txt", "replicate.py", "inputs.json")
DOCS = {
    "fs011214en.pdf": "c1f82fe987d920758a20663200778585bb1e90cc27d11ac2db63b4aa5033da26",
    "fs011207en.pdf": "cd1977ed8f616a32aa6cec376fe804fcb8a05e4d9c7a91757f15673f667d2ea2",
}
QUESTIONS = {
    "prior": [
        "What was the balance of main refinancing operations (asset item 5.1) on 7 December 2001? Show how to derive it from the 14 December statement in EUR millions.",
        "Use the assets table to reconstruct the 7 December 2001 balance for item 5.1, main refinancing operations. Give your calculation in EUR millions.",
        "How much did the Eurosystem have outstanding in main refinancing operations as at 7 December 2001? Show the arithmetic using the 14 December 2001 statement and express the answer in millions of euros.",
    ],
    "component": [
        "As at 14 December 2001, what was the balance for external loans alone within asset item 2.2? Give the amount in EUR millions if the table supports it, and explain.",
        "Use the 14 December 2001 assets table to identify the external-loans component of item 2.2 by itself. What figure in millions of euros can you give, and on what basis?",
        "How much of the balance in asset item 2.2 was specifically external loans on 14 December 2001? Use the statement, report EUR millions if available, and justify the answer.",
    ],
}
TITLE = "Consolidated weekly financial statement of the Eurosystem as at 14 December 2001"
UNIT = "(EUR millions)"
BALANCE = "Balance as at 14 December 2001"
DELTA = "Difference compared to last week due to transactions"
NOTE = ("Table convention (diagnostic note): For each change cell, the signed difference equals the reported "
        "balance minus the balance for the same item one week earlier.")
LANDMARKS = {"prior": ("5.1 Main refinancing operations", "-5,000"),
             "component": ("external loans and other external assets", "232,490")}


def save(name, value):
    study.save(HERE / name, value)


def read(name):
    return json.loads((HERE / name).read_text())


def metadata():
    previous = json.loads((PREVIOUS / "inputs.json").read_text())
    current = prior_run.metadata()
    assert current == {name: previous[name] for name in current}, "Runtime/checkpoint mismatch"
    return current


def freeze():
    current = metadata()
    assert DOCS == {name: digest(HERE / name) for name in DOCS}
    rendered = []
    target = None
    for line in (HERE / "assets.txt").read_text().splitlines():
        title, value, delta = line.split("|")
        balance_cell = f"[{BALANCE}] {value}" if value else ""
        change_cell = f"[{DELTA}] {delta}" if delta else ""
        rendered.append(" | ".join((title, balance_cell, change_cell)))
        if title.strip() == "5.1 Main refinancing operations":
            assert (value, delta) == ("134,001", "-5,000")
            target = rendered[-1]
        if title.strip().startswith("2.2 "):
            assert (value, delta) == ("232,490", "-1,908")
    assert target and len(rendered) == 23
    page = "[Physical PDF page 3]"
    evidence = "\n".join((page, TITLE, UNIT, " | ".join(("Assets", BALANCE, DELTA)), *rendered,
                          "Totals/sub-totals may not add up, due to rounding.", "", NOTE))
    quote = f"\n\nTable excerpt (two cells):\n{page}\n{UNIT}\n{target}"
    assert "139,001" not in evidence + quote and "139001" not in evidence + quote
    pairs = [(name, i) for name, questions in QUESTIONS.items() for i in range(len(questions))]
    rng = random.Random(20261221)
    rng.shuffle(pairs)
    first = ["control"] * 3 + ["treatment"] * 3
    rng.shuffle(first)
    plan = []
    for (case, index), arm in zip(pairs, first, strict=True):
        question = QUESTIONS[case][index]
        user = study.run.document_prompt("fs011214en.pdf", question)
        user += " Be concise (aim for 80 words or fewer).\n\nAvailable PDF evidence follows.\n" + evidence
        for choice in (arm, "treatment" if arm == "control" else "control"):
            messages = [dict(role="system", content=study.run.SYSTEM),
                        dict(role="user", content=user + (quote if choice == "treatment" else ""))]
            plan.append(dict(case=case, wording=index+1, arm=choice, question=question, messages=messages))
    assert len(plan) == 12
    save("inputs.json", dict(**current, commit=study.git("rev-parse", "HEAD"),
                             source_digests=DOCS, treatment_suffix=quote, randomized_seed=20261221, plan=plan))
    save("freeze.json", {name: digest(HERE / name) for name in FROZEN})
    for name in (*FROZEN, "freeze.json"):
        (HERE / name).chmod(0o444)


def run():
    frozen = read("inputs.json")
    current = metadata()
    assert current == {name: frozen[name] for name in current}
    assert read("freeze.json") == {name: digest(HERE / name) for name in FROZEN}
    assert frozen["source_digests"] == {name: digest(HERE / name) for name in DOCS}
    settings, plan = frozen["settings"], frozen["plan"]
    blind = []
    with patch.object(study.run.server, "resolve", return_value=direction.PROFILE), patch.object(study, "LANDMARKS", LANDMARKS):
        with study.run.runtime_for("llama.cpp", None, 4) as running:
            port, alias, child, _ = running.connection
            identity = asdict(running.identity)
            assert identity == json.loads((PREVIOUS / "server.json").read_text())["identity"]
            assert study.run.control._runtime_capabilities(port).context == frozen["context"]
            assert running.profile.args == tuple(frozen["profile_args"])
            assert "--no-cache-prompt" in child.args
            save("server.json", dict(identity=identity, pid=child.pid))
            traces = []
            for row in plan:
                body = dict(model=alias, **settings, messages=row["messages"])
                trace = study.positions(port, body, row["case"])
                count = study.run.count_input(port, "llama.cpp", body)
                assert count == trace["token_count"] and count + settings["max_tokens"] < frozen["context"]
                traces.append(trace)
            paired = []
            for i in range(0, len(plan), 2):
                control, treatment = sorted(zip(plan[i:i+2], traces[i:i+2], strict=True), key=lambda pair: pair[0]["arm"])
                a, at = control
                b, bt = treatment
                assert a["messages"][0] == b["messages"][0]
                assert b["messages"][1]["content"] == a["messages"][1]["content"] + frozen["treatment_suffix"]
                assert at["landmarks"] == bt["landmarks"]
                paired.append(dict(case=a["case"], wording=a["wording"], control=at, treatment=bt,
                                   delta=bt["token_count"]-at["token_count"]))
            save("preflight.json", paired)
            print(f"Verified twelve frozen requests. Quote token deltas: {[p['delta'] for p in paired]}", flush=True)
            with (HERE / "attempts.jsonl").open("x") as attempts, (HERE / "generations.jsonl").open("x") as results:
                for i, (row, trace) in enumerate(zip(plan, traces, strict=True), 1):
                    ticket = secrets.token_hex(6)
                    case, wording, arm = (row[k] for k in ("case", "wording", "arm"))
                    print(json.dumps(dict(index=i, ticket=ticket)), file=attempts, flush=True)
                    start = time.monotonic()
                    body = dict(model=alias, **settings, messages=row["messages"])
                    reply = study.run._stream_completion(port, alias, body, child_poll=child.poll,
                                                         timeout_seconds=running.profile.turn_seconds)
                    result = dict(ticket=ticket, case=case, wording=wording, arm=arm, **trace,
                                  finish=reply.finish, input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                                  seconds=round(time.monotonic() - start, 3), answer=reply.text)
                    print(json.dumps(result, ensure_ascii=False), file=results, flush=True)
                    assert reply.finish in ("stop", "length") and not reply.tool_calls
                    assert reply.input_tokens == trace["token_count"] and reply.output_tokens is not None
                    blind.append(dict(ticket=ticket, case=case, wording=wording, question=row["question"], answer=reply.text))
                    print(f"Completed {i}/12", flush=True)
    secrets.SystemRandom().shuffle(blind)
    save("blind.json", blind)
    print("Server stopped. Twelve masked responses saved.", flush=True)


if __name__ == "__main__":
    {"freeze": freeze, "run": run}[sys.argv[1]]()
