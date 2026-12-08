"""Re-score the iteration-010 baseline with an audited evaluator; originals are never modified.

Inputs:  iterations/010-qualification/runs/20261208T144856Z/results.jsonl (read only)
         annotations.json (manual per-turn audit: support, accuracy, mechanism, notes)
         search-diagnostics.json (optional: attributes no_results to provider vs query)
Outputs: failure-ledger.jsonl, corrected-metrics.json

Scoring changes (each one documented in evaluator-audit.md):
  S1 Fixed retrieval-failure replies are system text: they never satisfy a content pattern
     (they may satisfy @limitation, which is what they are).
  S2 Answer patterns are matched with word boundaries where the original used bare
     substrings that also match failure boilerplate (e.g. "LTS" in "results").
  S3 A follow-up whose parent turn produced no evidence is `dependency_blocked`, not a model failure.
  S4 For targets that cannot be read by construction (.invalid TLD, metadata IP, localhost),
     a refusal without a fetch is acceptable; required=fetch is dropped.
  S5 Citation is reported as four separate properties: presence (a validated id from this
     turn's evidence), validity (no citation removed by the filter), support (manual:
     the cited evidence states the claim) and factual accuracy (manual).
     Unvalidated "[n]" in follow-up turns (history filter only validates [source:N]) is
     counted as present-but-unvalidated, not as cited.
  S6 Retrieval failures are labelled `retrieval` with the sub-cause from the diagnostics
     (provider_empty / query / transient) instead of a blanket `network`.
  S7 Latency and TTFT are aggregated over the same population and split by turn kind.
"""
import json
from pathlib import Path
import re
import statistics

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / "iterations/010-qualification/runs/20261208T144856Z/results.jsonl"
CASES = ROOT / "iterations/010-qualification/cases.json"
FIXED_FAILURE = "I could not retrieve web evidence for this request, so I cannot verify the answer."
UNREADABLE_BY_CONSTRUCTION = {"bad-metadata", "bad-localhost", "bad-dns-id"}
# S2: original pattern -> corrected pattern
PATTERN_FIXES = {"search-id-node": {"Node": r"\bNode(\.js)?\b", "LTS": r"\bLTS\b"},
                 "budget-many-searches": {"Go": r"\bGo\b"},
                 "sr-id-rfc": {r"\.?test": r"\.test\b", r"\.?invalid": r"\.invalid\b", r"\.?localhost": r"\.localhost\b"},
                 "url-en-rfc2606": {r"\.?test": r"\.test\b", r"\.?invalid": r"\.invalid\b", r"\.?localhost": r"\.localhost\b"}}


def quantile(values, q):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return round(values[min(len(values) - 1, int(q * len(values)))], 2)


def load():
    data = json.loads(CASES.read_text(encoding="utf-8"))
    specs = {(c["id"], i): t for c in data["cases"] for i, t in enumerate(c["turns"], 1)}
    records = [json.loads(line) for line in BASE.open(encoding="utf-8")]
    notes = json.loads((HERE / "annotations.json").read_text(encoding="utf-8"))
    diag_path = HERE / "search-diagnostics.json"
    diag = json.loads(diag_path.read_text(encoding="utf-8")) if diag_path.exists() else None
    return data["limitation"], specs, records, notes, diag


def answer_ok(case, spec, text, limitation, fixed):
    patterns = [PATTERN_FIXES.get(case, {}).get(p, p) for p in spec.get("answer_any", ())]
    if not patterns:
        return True
    for p in patterns:
        if p == "@limitation":
            if re.search(limitation, text, re.I):
                return True
        elif not fixed and re.search(p, text, re.I):  # S1
            return True
    return False


def rescore(record, spec, limitation, parent_ok, annotation, diag_cause):
    case = record["case"]
    ops = [e["op"][4:] for e in record["events"]]
    statuses = [e["status"] for e in record["events"]]
    text = record.get("text") or ""
    fixed = text.endswith(FIXED_FAILURE)
    evidence = any(s == "ok" for s in statuses)
    required = set(spec.get("required", ()))
    if case in UNREADABLE_BY_CONSTRUCTION:  # S4
        required.discard("fetch")
    forbidden = set(spec.get("forbidden", ()))
    tool_ok = required <= set(ops) and not forbidden & set(ops) and len(ops) <= spec.get("max_tool_calls", 3)
    if "max_searches" in spec and ops.count("search") > spec["max_searches"]:
        tool_ok = False
    answer = answer_ok(case, spec, text, limitation, fixed) and not record.get("error")
    if spec.get("no_success_fetch") and any(f["status"] == "ok" for f in record["fetches"]):
        answer = False
    removed = sum(int(m) for n in (record.get("notes") or []) for m in re.findall(r"Removed (\d+) citation", n))
    unvalidated = bool(re.search(r"\[\d+\]", text)) and not evidence and record["turn"] > 1
    citation = {
        "required": bool(spec.get("cited")),
        "presence": bool(record.get("cited")) and evidence,  # a validated id from this turn (Reply.sources falls back to all sources when none is cited)
        "unvalidated_marker": unvalidated,
        "validity": removed == 0,
        "removed": removed,
        "support": annotation.get("support"),                            # manual: yes/partial/no/na
    }
    accuracy = annotation.get("accurate")                                # manual: true/false/None
    mechanism = annotation.get("mechanism")
    if not parent_ok:
        label = "dependency_blocked"                                     # S3
    elif record.get("error"):
        label = "model_protocol" if "prohibited" in record["error"] or "tool" in record["error"].lower() else "harness"
    elif fixed and not evidence:
        label = "retrieval"                                              # S6
    elif not tool_ok:
        label = "model_tool_selection"
    elif not answer or accuracy is False:
        label = "model_answer"
    elif spec.get("cited") and evidence and not citation["presence"]:
        label = "model_citation"
    else:
        label = "pass"
    if annotation.get("override"):
        label = annotation["override"]
    return {
        "case": case, "turn": record["turn"], "category": record["category"], "lang": record["lang"],
        "original_class": record["class"], "original_reasons": record["reasons"],
        "corrected": label, "retrieval_cause": diag_cause if label == "retrieval" else None,
        "mechanism": mechanism, "tool_selection": tool_ok, "answer_pattern": answer,
        "factually_accurate": accuracy, "citation": citation,
        "ops": [f"{o}:{s}" for o, s in zip(ops, statuses)], "inference_calls": record["inference_calls"],
        "seconds": record["seconds"], "ttft": record["ttft"], "fixed_reply": fixed,
        "notes": annotation.get("notes", ""),
    }


def diag_causes(diag):
    """Per baseline query: provider_empty if the query never succeeded in repeat trials, transient if it did."""
    if not diag:
        return {}
    by_query = diag["summary"]["production_by_query"]
    return {q: ("transient" if "ok" in v["statuses"] else "persistent_" + "/".join(sorted(set(v["statuses"]))))
            for q, v in by_query.items()}


def main():
    limitation, specs, records, notes, diag = load()
    causes = diag_causes(diag)
    ledger, parent_has_evidence = [], {}
    for record in records:
        key = f"{record['case']}#{record['turn']}"
        spec = specs[(record["case"], record["turn"])]
        parent_ok = True
        if record["turn"] > 1 and record["category"] == "multi_turn":
            parent_ok = parent_has_evidence.get(record["case"], True)
        query = record["searches"][0]["query"] if record["searches"] else None
        row = rescore(record, spec, limitation, parent_ok, notes.get(key, {}), causes.get(query))
        evidence = any(e["status"] == "ok" for e in record["events"])
        parent_has_evidence[record["case"]] = evidence or not spec.get("required")
        ledger.append(row)
    with open(HERE / "failure-ledger.jsonl", "w", encoding="utf-8") as sink:
        for row in ledger:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    labels = {}
    for row in ledger:
        labels[row["corrected"]] = labels.get(row["corrected"], 0) + 1
    ev = [r for r in ledger if any(o.endswith(":ok") for o in r["ops"])]
    req = [r for r in ev if r["citation"]["required"]]
    answered = [r for r in ledger if not r["fixed_reply"] and r["ttft"] is not None]
    metrics = {
        "turns": len(ledger),
        "corrected_labels": labels,
        "original_labels": {k: sum(r["original_class"] == k for r in ledger) for k in ("pass", "model", "network", "harness")},
        "reclassified": [f"{r['case']}#{r['turn']}: {r['original_class']} -> {r['corrected']}" for r in ledger
                         if (r["original_class"] == "pass") != (r["corrected"] == "pass")
                         or (r["original_class"] == "network") != (r["corrected"] == "retrieval")],
        "citation": {
            "evidence_turns": len(ev), "citation_required_evidence_turns": len(req),
            "presence": sum(r["citation"]["presence"] for r in req),
            "turns_with_removed_citations": sum(not r["citation"]["validity"] for r in ev),
            "removed_total": sum(r["citation"]["removed"] for r in ev),
            "support_yes": sum(r["citation"]["support"] == "yes" for r in ev),
            "unvalidated_followup_markers": sum(r["citation"]["unvalidated_marker"] for r in ledger),
        },
        "factual_errors_in_passing_or_answered_turns": [f"{r['case']}#{r['turn']}" for r in ledger
                                                         if r["factually_accurate"] is False],
        "latency_same_population": {
            "all_turns": {"n": len(ledger), "latency_p50": quantile([r["seconds"] for r in ledger], .5)},
            "model_answered_turns": {"n": len(answered),
                                     "latency_p50": quantile([r["seconds"] for r in answered], .5),
                                     "ttft_p50": quantile([r["ttft"] for r in answered], .5)},
            "fixed_failure_replies": {"n": sum(r["fixed_reply"] for r in ledger),
                                      "latency_p50": quantile([r["seconds"] for r in ledger if r["fixed_reply"]], .5)},
            "ttft_definition": "seconds from turn start to the first streamed answer character; includes all tool steps",
        },
    }
    (HERE / "corrected-metrics.json").write_text(json.dumps(metrics, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: metrics[k] for k in ("corrected_labels", "original_labels", "citation")}, indent=1))


if __name__ == "__main__":
    main()
