"""Development-only page coverage and prompt costs. No answers are generated."""
import csv
import json
from pathlib import Path

import run
from audit import HERE, checked_pdf, manifest


def questions():
    with (HERE / "development.tsv").open(newline="") as f:
        original = list(csv.DictReader(f, delimiter="\t"))
    with Path(__file__).with_name("rewordings.tsv").open(newline="") as f:
        variants = list(csv.DictReader(f, delimiter="\t"))
    documents = {d["id"]: d for d in manifest() if d["split"] == "development" and d["kind"] != "scan"}
    use = [c for c in original if c["document"] in documents]
    if [q["id"] for q in use] != [q["id"] for q in variants]:
        raise ValueError("Expected aligned rewrites for every non-scan development question")
    return documents, list(zip(use, variants))


def compare(running=None):
    docs, pairs = questions()
    results = {variant: [] for variant in ("original", "english", "indonesian")}
    for doc_id, doc in docs.items():
        document = run.Document(checked_pdf(HERE / "corpus", doc))
        for case, variants in pairs:
            if case["document"] != doc_id:
                continue
            for label, rows in results.items():
                question = case["question"] if label == "original" else variants[label]
                baseline = document.select(question)
                selected, overrides, trace = document.adaptive_text(question, baseline)
                # Read the reference pages only after selection.
                required = set(map(int, case["pdf_pages"].split(",")))
                row = dict(case=case["id"], baseline=baseline, proposed=selected,
                           baseline_hit=required.issubset(baseline),
                           proposed_hit=required.issubset(set(selected) - set(trace["withheld"])),
                           reason=trace["reason"], layout=trace["layout"], withheld=trace["withheld"])
                if running:
                    port, alias, _, _ = running.connection
                    prompt = run.document_prompt(document.path.name, question)
                    for name, pages, replacements in (("baseline", baseline, {}), ("proposed", selected, overrides)):
                        content = document.parts(pages, "B", prompt, replacements=replacements)
                        payload = {"model": alias, "messages": [{"role": "system", "content": run.SYSTEM},
                                                               {"role": "user", "content": content}]}
                        row[name + "_tokens"] = run.count_input(port, running.identity.engine, payload)
                rows.append(row)
    summary = {}
    for label, rows in results.items():
        group = {"cases": len(rows)}
        for method in ("baseline", "proposed"):
            group[method + "_hits"] = sum(r[method + "_hit"] for r in rows)
            if running:
                group[method + "_tokens"] = sum(r[method + "_tokens"] for r in rows)
        group["losses"] = [r["case"] for r in rows if r["baseline_hit"] and not r["proposed_hit"]]
        group["gains"] = [r["case"] for r in rows if not r["baseline_hit"] and r["proposed_hit"]]
        group["misses"] = [r["case"] for r in rows if not r["proposed_hit"]]
        summary[label] = group
    return {"split": "development", "excluded": "scan", "summary": summary, "cases": results}


if __name__ == "__main__":
    with run.runtime_for("llama.cpp", None, 4) as running:
        report = compare(running)
        report.update(checkpoint=running.identity.checkpoint, runtime=running.identity.runtime)
        print(json.dumps(report, indent=2))
