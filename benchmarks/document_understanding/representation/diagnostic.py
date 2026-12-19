"""Follow-up C arms. Only reuse archived controls whose prompts match byte-for-byte."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import random
import re
import secrets
import time

import study
import review

HERE = study.BASE / "followup"
CASES = ("treaty", "prior", "bonds")


def reorder(blocks: list) -> None:
    if blocks[::2] != ["Article I", "Article II", "Article III"] or len(blocks) != 6:
        raise ValueError("Expected three intact articles")
    blocks[:4] = blocks[2:4] + blocks[:2]


def repeat(rows: list[list[str]]) -> None:
    """Repeat the scope path of every numeric cell in the existing table."""
    _, first, second, third, last = rows[0]
    parent, week = first.split(" [")
    change, date = second.split(" [")
    previous = third.removesuffix("]]")
    headers = [f"{parent} [{week}]", f"{parent} [{change} [{date}]]",
               f"{parent} [{change} [{previous}]]", last]
    for row in rows[1:]:
        row[1:] = [f"[{name}] {value}" for name, value in zip(headers, row[1:], strict=True)]


def transform(source: dict) -> str:
    adjusted = deepcopy(source)
    if source["document"] == "treaty-116-1":
        body = adjusted["pages"]["9"]
        reorder(body)
        original = deepcopy(adjusted)
        original["pages"]["9"][:4] = body[2:4] + body[:2]
    elif source["document"] == "fed2024":
        repeat(adjusted["pages"]["3"][3]["rows"])
        original = deepcopy(adjusted)
        for row in original["pages"]["3"][3]["rows"][1:]:
            row[1:] = [value.rsplit("] ", 1)[1] for value in row[1:]]
    else:
        raise ValueError("Unexpected excerpt")
    if original != source:
        raise ValueError("Lossy transformation")
    return study.render(adjusted, "A")


def request(case: str, number: int, alias: str, modified: bool) -> dict:
    pair = study.messages(case, number, "A")
    if modified:
        key = study.load("questions.json")[case]["source"]
        source = study.load("evidence.json")[key]
        evidence = study.render(source, "A")
        text = pair[1]["content"]
        if not text.endswith(evidence):
            raise ValueError("Evidence boundary mismatch")
        pair[1]["content"] = text.removesuffix(evidence) + transform(source)
    return dict(model=alias, **study.OPTIONS, messages=pair)


def controls() -> dict:
    return {(r["case"], r["wording"]): r for r in review.load(study.BASE / "rows.jsonl")
            if r["case"] in CASES and r["arm"] == "A"}


def run_trial(folder: Path) -> None:
    config = study.load("config.json")
    if (study.git("status", "--porcelain") or study.verify() != config["pdfs"]
            or study.OPTIONS != config["settings"] or study.run.MODEL_SHA256 != config["checkpoint_sha256"]
            or study.run.digest(study.ROOT / "bin/llama/llama-server") != config["server_sha256"]):
        raise ValueError("Check clean revision, runtime, model and inputs")
    folder.mkdir(parents=True)
    previous = controls()
    order = [(c, i) for c in CASES for i in (1, 2, 3)]
    random.Random(271828).shuffle(order)
    hidden, key = [], {}
    with study.run.runtime_for("llama.cpp", None, 4) as running:
        port, alias, child, _ = running.connection
        context = study.run.control._runtime_capabilities(port).context
        if context != config["context"] or running.identity.runtime != config["identity"]["runtime"]:
            raise ValueError("Incompatible server")
        plan = []
        for case, i in order:
            old = previous[case, i]
            reference = request(case, i, alias, False)
            same = study.positions(port, reference, case)
            if any(old[k] != v for k, v in same.items()):
                raise ValueError("Original prompt did not reproduce")
            body = request(case, i, alias, True)
            trace = study.positions(port, body, case)
            count = study.run.count_input(port, "llama.cpp", body)
            if count != trace["token_count"] or count + 512 + study.run.CONTEXT_MARGIN > context:
                raise ValueError("Preflight failed")
            plan.append((case, i, body, trace))
        config.update(commit=study.git("rev-parse", "HEAD"), controls_sha256=study.run.digest(study.BASE / "rows.jsonl"),
                      plan_sha256=study.run.digest(HERE / "plan.md"), diagnostic_sha256=study.run.digest(Path(__file__)))
        study.save(folder / "config.json", config)
        print("All nine archived controls reproduced at input and all candidates preflighted", flush=True)
        with (folder / "rows.jsonl").open("x") as output:
            for j, (case, i, body, trace) in enumerate(plan, 1):
                start = time.monotonic()
                reply = study.run._stream_completion(port, alias, body, child_poll=child.poll,
                                                     timeout_seconds=running.profile.turn_seconds)
                row = dict(case=case, wording=i, arm="C-order" if case == "treaty" else "C-repeat",
                           ticket=secrets.token_hex(6), **trace, finish=reply.finish, input_tokens=reply.input_tokens,
                           output_tokens=reply.output_tokens, seconds=round(time.monotonic() - start, 3), answer=reply.text)
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                if (reply.finish not in ("stop", "length") or reply.tool_calls
                        or reply.input_tokens != trace["token_count"] or reply.output_tokens is None):
                    raise ValueError("Invalid generation")
                for r in (previous[case, i], row):
                    ticket = secrets.token_hex(6)
                    key[ticket] = r["ticket"]
                    hidden.append(dict(ticket=ticket, case=case, wording=i, answer=r["answer"]))
                print(f"Completed {j}/{len(plan)}", flush=True)
    secrets.SystemRandom().shuffle(hidden)
    study.save(folder / "masked.json", hidden)
    study.save(folder / "key.json", key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run):
        parser.error("Choose a fresh run name")
    run_trial(study.HERE / "runs" / args.run)
