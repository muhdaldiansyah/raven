"""Measure cross-language selection and complete input costs. No answers are requested."""
import csv
import json
import time

import run
from audit import HERE, checked_pdf
from selection_probe import questions


def token_count(running, content):
    port, alias, _, _ = running.connection
    payload = {"model": alias, "messages": [{"role": "system", "content": run.SYSTEM},
                                           {"role": "user", "content": content}]}
    return run.count_input(port, running.identity.engine, payload)


def trial(running, document, question):
    prompt = run.document_prompt(document.path.name, question)
    original = document.select(question)
    before, before_text, before_trace = document.adaptive_text(question, original)
    old = document.parts(before, "B", prompt, replacements=before_text)
    before_count = token_count(running, old)
    query, trace = run.reformulate(running, document.pages, question)
    if query == question:
        after, after_trace, after_count = before, before_trace, before_count
    else:
        after, overrides, after_trace = document.adaptive_text(query, document.select(query))
        new = document.parts(after, "B", prompt, replacements=overrides)
        after_count = token_count(running, new)

    # Keep the public question and model output without the ephemeral server alias.
    trace.pop("request", None)
    if trace["input_tokens"] is None or trace["output_tokens"] is None:
        raise ValueError("Incomplete query usage. Do not report unmeasured cost as zero.")
    return dict(question=question, control_pages=before, control_withheld=before_trace["withheld"],
                candidate_pages=after, candidate_withheld=after_trace["withheld"],
                control_tokens=before_count, answer_prompt_tokens=after_count,
                combined_input_tokens=after_count + trace["input_tokens"], reformulation=trace)


def score(records):
    result = {"cases": len(records)}
    for key in ("control", "candidate"):
        result[key + "_hits"] = sum(r[key + "_hit"] for r in records)
    result["gains"] = [r["id"] for r in records if r["candidate_hit"] and not r["control_hit"]]
    result["losses"] = [r["id"] for r in records if not r["candidate_hit"] and r["control_hit"]]
    result["misses"] = [r["id"] for r in records if not r["candidate_hit"]]
    for field in ("control_tokens", "answer_prompt_tokens", "combined_input_tokens"):
        result[field] = sum(r[field] for r in records)
    attempts = [r["reformulation"] for r in records if r["reformulation"]["decision"] != "skipped"]
    result["attempts"] = len(attempts)
    result["accepted"] = sum(t["decision"] == "accepted" for t in attempts)
    for field in ("seconds", "input_tokens", "output_tokens"):
        result["rewrite_" + field] = sum(t[field] for t in attempts)
    return result


def measure(running):
    docs, pairs = questions()
    with (HERE / "indonesian-check.tsv").open(newline="") as f:
        second = list(csv.DictReader(f, delimiter="\t"))
    if [q["id"] for q, _ in pairs] != [q["id"] for q in second]:
        raise ValueError("Question IDs must match the non-scan development split")
    groups = {"development": [], "new_phrasing": []}
    start = time.monotonic()
    for doc_id, info in docs.items():
        document = run.Document(checked_pdf(HERE / "corpus", info))
        for (case, phrasing), extra in zip(pairs, second):
            if case["document"] != doc_id:
                continue
            for group, question in (("development", phrasing["indonesian"]), ("new_phrasing", extra["question"])):
                row = trial(running, document, question)
                # Ground truth enters only after the prompts have been finalized and counted.
                required = set(map(int, case["pdf_pages"].split(",")))
                for key in ("control", "candidate"):
                    effective = set(row[key + "_pages"]) - set(row[key + "_withheld"])
                    row[key + "_hit"] = required.issubset(effective)
                groups[group].append({"id": case["id"], **row})
    return {"split": "development", "runtime": running.identity.runtime,
            "checkpoint": running.identity.checkpoint, "model_sha256": run.MODEL_SHA256,
            "threads": 4, "temperature": 0, "seed": 271828, "cache_prompt": False,
            "query_max_output": run.cross_language.MAX_OUTPUT,
            "query_instruction": run.cross_language.SYSTEM, "elapsed_s": time.monotonic() - start,
            "sources": {f: run.digest(HERE / f) for f in ("development.tsv", "rewordings.tsv", "indonesian-check.tsv",
                                                          "manifest.json", "cross_language.py", "evidence_selection.py")},
            "summary": {key: score(rows) for key, rows in groups.items()}, "records": groups}


if __name__ == "__main__":
    with run.runtime_for("llama.cpp", None, 4) as server:
        print(json.dumps(measure(server), indent=2, ensure_ascii=False))
