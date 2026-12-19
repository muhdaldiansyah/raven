"""Summarize predeclared public pairs from local transcripts after model runs."""
import argparse
import csv
import json
import re

import run
from audit import HERE, checked_pdf, extract_pages, manifest
from diagnose import ANCHORS

CASES = ("NA3", "JS1", "FR3", "FR4")
SETTINGS = ("identity", "checkpoint_sha256", "projector_sha256", "effective_context", "temperature", "threads",
            "seed", "max_output", "cache_prompt_requested", "manifest_sha256", "cases_sha256", "indonesian_sha256")


def _load(folder, case, variant, question, doc_id, expected_lines):
    meta = json.loads((folder / "metadata.json").read_text())
    if (meta["split"] != "development" or not meta["complete"] or not meta["adaptive_text"] or meta.get("indonesian_answer")
            or meta.get("reformulate", False) != (variant == "reform") or meta["documents"] != [doc_id]
            or meta["diagnostic_pages"] or meta["diagnostic_poppler_layout"]
            or meta["indonesian_sha256"] != run.digest(HERE / "rewordings.tsv")):
        raise ValueError(f"Wrong run conditions for {case}")
    rows = folder / "rows.jsonl"
    row = json.loads(rows.read_text())
    if row["case"] != case or row["arm"] != "B" or row["turn"] != 1 or len(row["request_steps"]) != 1:
        raise ValueError("Expected exactly one structured text answer per run")
    request = row["request_steps"][0]["request"]
    system, user = request["messages"]
    prompt = run.document_prompt(doc_id + ".pdf", question)
    if (system != dict(role="system", content=run.SYSTEM)
            or user["role"] != "user" or not user["content"].startswith(prompt + "\n\nAvailable PDF evidence follows.")):
        raise ValueError("The answer instruction or original question changed")
    actual = re.split(r"\n\[Physical PDF page (\d+)\]\n", user["content"])[1:]
    evidence = {int(num): text for num, text in zip(actual[::2], actual[1::2])}
    if list(evidence) != row["selected_pdf_pages"]:
        raise ValueError("Page identities do not match recorded request")
    support = {n: [page for page, text in evidence.items() if line in text]
               for n, line in expected_lines.items()}
    rewrite = row.get("reformulation")
    if rewrite and "request" in rewrite:
        payload = rewrite.pop("request")
        if (payload["model"] != request["model"] or "tools" in payload
                or payload["messages"] != [dict(role="system", content=run.cross_language.SYSTEM),
                                          dict(role="user", content=question)]):
            raise ValueError("Unexpected translation input")
    result = {k: v for k, v in row.items() if k not in ("request_steps", "case", "turn", "document", "arm")}
    for key in ("input_tokens", "output_tokens"):
        values = (row[key], rewrite[key] if rewrite else 0)
        result["combined_" + key] = None if None in values else sum(values)
    result.update(commit=meta["commit"], dirty=meta["dirty"], rows_sha256=run.digest(rows),
                  sampled_process_peak_rss_kib=meta["runtime_peak_sampled_rss_kib"], anchor_lines_in_pages=support)
    return {key: meta[key] for key in SETTINGS}, result


def summarize(prefix):
    docs = {d["id"]: d for d in manifest() if d["split"] == "development"}
    with (HERE / "development.tsv").open(newline="") as source:
        mapping = {r["id"]: r["document"] for r in csv.DictReader(source, delimiter="\t")}
    with (HERE / "rewordings.tsv").open(newline="") as source:
        questions = {r["id"]: r["indonesian"] for r in csv.DictReader(source, delimiter="\t")}
    records, config = {}, None
    for case in CASES:
        doc_id = mapping[case]
        path = checked_pdf(HERE / "corpus", docs[doc_id])
        pages = extract_pages(path.read_bytes())
        lines = "\n\n".join(p.rstrip() or "[No extractable text]" for p in pages).splitlines()
        anchors = {n: lines[n - 1].strip() for n in ANCHORS[case]}
        records[case] = {"document": doc_id, "question": questions[case]}
        for variant in ("control", "reform"):
            folder = HERE / "runs" / f"{prefix}-{case}-{variant}"
            settings, row = _load(folder, case, variant, questions[case], doc_id, anchors)
            if config and settings != config:
                raise ValueError("Mismatched checkpoint, runtime, sampling or inputs")
            config = settings
            records[case][variant] = row
    summary = {}
    for key in ("seconds", "combined_input_tokens", "combined_output_tokens"):
        summary[key] = {}
        for variant in ("control", "reform"):
            values = [r[variant][key] for r in records.values()]
            summary[key][variant] = None if None in values else sum(values)
    return {"settings": config, "summary": summary, "pairs": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="id3")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.prefix):
        parser.error("Use a run prefix without path separators")
    print(json.dumps(summarize(args.prefix), ensure_ascii=False, indent=2))
