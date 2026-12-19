"""Summarize predeclared public pairs from local transcripts after model runs."""
import argparse
import csv
import hashlib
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
    if (meta["split"] != "development" or not meta["complete"] or not meta["adaptive_text"]
            or meta.get("indonesian_answer", False) != (variant == "direct")
            or meta.get("reformulate", False) != (variant != "control") or meta["documents"] != [doc_id]
            or meta["diagnostic_pages"] or meta["diagnostic_poppler_layout"]
            or meta["indonesian_sha256"] != run.digest(HERE / "rewordings.tsv")):
        raise ValueError(f"Wrong run conditions for {case}")
    rows = folder / "rows.jsonl"
    row = json.loads(rows.read_text())
    if row["case"] != case or row["arm"] != "B" or row["turn"] != 1 or len(row["request_steps"]) != 1:
        raise ValueError("Expected exactly one structured text answer per run")
    request = row["request_steps"][0]["request"]
    system, user = request["messages"]
    instruction = run.indonesian_prompt if variant == "direct" else run.document_prompt
    prompt = instruction(doc_id + ".pdf", question)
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
    # Raven generates a fresh model alias at each launch. Compare the checkpoint
    # and runtime from SETTINGS across runs and the two aliases within each run.
    options = {key: value for key, value in request.items() if key not in ("messages", "model")}
    return {key: meta[key] for key in SETTINGS}, result, (options, user["content"][len(prompt):])


def _check_answer(case, question, doc_id, rows, requests):
    before, after = rows["reform"], rows["direct"]
    if (requests["reform"] != requests["direct"] or before["selected_pdf_pages"] != after["selected_pdf_pages"]
            or before["reformulation"]["response"] != after["reformulation"]["response"]):
        raise ValueError(f"The evidence, options or translation changed for {case}")
    # Length-limited responses are observed failures. Preserve their full output.
    if any(row["finish"] not in ("stop", "length") or row["error"] or not row["input_count_matches_usage"]
           for row in (before, after)):
        raise ValueError(f"Missing or miscounted answer for {case}")
    return {
        "case": case, "role": "post-hoc diagnostic", "commit": after["commit"], "dirty": after["dirty"],
        "reform_rows_sha256": before["rows_sha256"], "direct_rows_sha256": after["rows_sha256"],
        "evidence_sha256": hashlib.sha256(requests["direct"][1].encode()).hexdigest(),
        "reform_prompt": run.document_prompt(doc_id + ".pdf", question),
        "direct_prompt": run.indonesian_prompt(doc_id + ".pdf", question),
        "selected_pdf_pages": after["selected_pdf_pages"], "query": after["reformulation"]["response"],
        "rewrite_seconds": after["reformulation"]["seconds"], "total_seconds": after["seconds"],
        "combined_input_tokens": after["combined_input_tokens"], "combined_output_tokens": after["combined_output_tokens"],
        "sampled_process_peak_rss_kib": after["sampled_process_peak_rss_kib"],
        "finish": after["finish"], "answer_tokens": after["output_tokens"], "answer": after["answer"],
    }


def summarize(prefix, answer_check=False):
    docs = {d["id"]: d for d in manifest() if d["split"] == "development"}
    with (HERE / "development.tsv").open(newline="") as source:
        mapping = {r["id"]: r["document"] for r in csv.DictReader(source, delimiter="\t")}
    with (HERE / "rewordings.tsv").open(newline="") as source:
        questions = {r["id"]: r["indonesian"] for r in csv.DictReader(source, delimiter="\t")}
    records, config = {}, None
    cases = ("NA3", "FR4") if answer_check else CASES
    variants = ("reform", "direct") if answer_check else ("control", "reform")
    for case in cases:
        doc_id = mapping[case]
        path = checked_pdf(HERE / "corpus", docs[doc_id])
        pages = extract_pages(path.read_bytes())
        lines = "\n\n".join(p.rstrip() or "[No extractable text]" for p in pages).splitlines()
        anchors = {n: lines[n - 1].strip() for n in ANCHORS[case]}
        records[case] = {"document": doc_id, "question": questions[case]}
        requests = {}
        for variant in variants:
            folder = HERE / "runs" / f"{prefix}-{case}-{variant}"
            settings, row, requests[variant] = _load(folder, case, variant, questions[case], doc_id, anchors)
            if config and settings != config:
                raise ValueError("Mismatched checkpoint, runtime, sampling or inputs")
            config = settings
            records[case][variant] = row
        if answer_check:
            records[case] = _check_answer(case, questions[case], doc_id, records[case], requests)
    if answer_check:
        return records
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
    parser.add_argument("--answer-check", action="store_true",
                        help="Verify the two post-hoc answer instructions against the reformulated prompts")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.prefix):
        parser.error("Use a run prefix without path separators")
    print(json.dumps(summarize(args.prefix, args.answer_check), ensure_ascii=False, indent=2))
