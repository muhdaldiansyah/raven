"""Count prompt tokens and reference-page coverage. No decoding or held-out input."""
import csv
import json
from statistics import median

import run
from audit import HERE, checked_pdf, manifest
from diagnose import reference_pages


def measure(running):
    port, alias, _, _ = running.connection
    with (HERE / "development.tsv").open(newline="") as source:
        cases = list(csv.DictReader(source, delimiter="\t"))
    results, ranks = {}, {}
    full = {}
    for doc in manifest():
        if doc["split"] != "development" or doc["kind"] == "scan":
            continue
        source = checked_pdf(HERE / "corpus", doc)
        document = run.Document(source)
        full[doc["id"]] = run.document_token_probe(running, source)
        if "error" in full[doc["id"]]:
            raise ValueError(full[doc["id"]])
        for case in cases:
            if case["document"] != doc["id"]:
                continue
            question = case["question"]
            prompt = run.document_prompt(source.name, question)
            reference = [int(n) for n in case["pdf_pages"].split(",")]
            original = document.select(question)
            ranked = run.rank_pages(document.pages, question)
            ranks[case["id"]] = {page: ranked.index(page) + 1 for page in reference}
            variants = {f"top_{count}": sorted(ranked[:count]) for count in (1, 3, 5)}
            assert variants["top_3"] == original
            variants["reference_aware_3"] = reference_pages(document.pages, question,
                                                             original, disambiguate=True)
            variants["manual"] = reference
            cache = {}
            for label, pages in variants.items():
                if tuple(pages) not in cache:
                    content = document.parts(pages, "B", prompt)
                    payload = {"model": alias, "messages": [{"role": "system", "content": run.SYSTEM},
                                                           {"role": "user", "content": content}]}
                    cache[tuple(pages)] = run.count_input(port, running.identity.engine, payload)
                results.setdefault(label, {})[case["id"]] = {
                    "pages": pages, "covers": set(reference).issubset(pages), "tokens": cache[tuple(pages)]}
    summary = {}
    for label, records in results.items():
        tokens = [row["tokens"] for row in records.values()]
        summary[label] = {"cases": len(tokens), "covered": sum(r["covers"] for r in records.values()),
                          "total_tokens": sum(tokens), "median_tokens": median(tokens), "max_tokens": max(tokens),
                          "misses": [key for key, row in records.items() if not row["covers"]]}
    return {"runtime": running.identity.runtime, "checkpoint": running.identity.checkpoint,
            "split": "development", "excluded_kind": "scan", "full_document": full,
            "summary": summary, "reference_ranks": ranks, "cases": results}


if __name__ == "__main__":
    with run.runtime_for("llama.cpp", None, 4) as running:
        print(json.dumps(measure(running), indent=2))
