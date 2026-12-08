"""Deterministic qualification runner for search-reliability-v1.

Runs S0-S6 arms over the frozen corpus, writes raw/normalized results,
relevance grades (lexical heuristic + manual flag), measurements, and telemetry.

Usage:
  PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-reliability-v1/reproduction_scripts/run_search_qualification.py --limit 12 --arm S0,S1,S4

Live calls respect free quotas; You.com free is 100/day. Use --limit to stay under quota.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
SEARCH_EXPERIMENT_DIR = ROOT / "iterations" / "search-reliability-v1"

import sys
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".raven" / "search-9.16.1"))

import search as srch  # noqa: E402


def load_corpus(path: Path):
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            cases.append(json.loads(line))
    return cases


def grade_relevant(case: dict, hits: list[srch.SearchHit]) -> tuple[bool, bool, str]:
    """Lexical relevance heuristic for development (not proof)."""
    if not hits:
        return False, False, "no_hits"
    query_terms = set(case["query"].lower().replace(".", " ").split())
    query_terms = {t for t in query_terms if len(t) >= 4}
    relevant = False
    date_eligible = False
    for h in hits:
        blob = (h.title + " " + h.snippet).lower()
        hits_terms = sum(1 for t in query_terms if t in blob)
        if hits_terms >= max(1, min(2, len(query_terms) // 2)):
            relevant = True
            break
    # Date eligible: has published_at and freshness window demands it
    if case["freshness"] in ("today", "day", "week", "month", "year"):
        for h in hits:
            if h.published_at:
                # crude check: string non-empty; strict window checked in run.py date_status for prod
                date_eligible = True
                break
    else:
        date_eligible = relevant  # not required
    return relevant, date_eligible, "lexical_heuristic"


def run_arm(cases: list[dict], arm: str):
    """Execute one arm. Returns (raw_rows, normalized_rows, grades, latencies)."""
    raw_rows, norm_rows, grades, latencies = [], [], [], []
    providers_for_arm = {
        "S0": [srch.DDGSProvider("auto")],
        "S1": [srch.DDGSProvider("yahoo")],  # best explicit per pilot (yahoo most reliable)
        "S3": [srch.FirecrawlProvider()],
        "S4": [srch.YouComFreeProvider()],
        "S5": [srch.DDGSProvider("auto"), srch.YouComFreeProvider()],
        "S6": [srch.YouComFreeProvider(), srch.DDGSProvider("auto")],
    }
    providers = providers_for_arm.get(arm)
    if providers is None:
        return [], [], [], []

    MAX_ATTEMPTS = 2 if arm in ("S5", "S6") else 1
    DEADLINE = 10.0

    for case in cases:
        req = srch.SearchRequest(
            query=case["query"], mode=case["mode"], freshness=case["freshness"],
            region=case["region"], max_results=5,
        )
        budget = srch.SearchBudget(deadline_seconds=DEADLINE, max_attempts=MAX_ATTEMPTS)
        t0 = time.time()
        resp = srch.search_with_recovery(req, providers, budget)
        elapsed = time.time() - t0
        latencies.append(resp.elapsed_seconds)

        raw = {
            "case_id": case["id"], "arm": arm, "query": case["query"],
            "mode": case["mode"], "freshness": case["freshness"], "region": case["region"],
            "status": resp.status, "provider": resp.provider,
            "diagnostic_code": resp.diagnostic_code, "elapsed_seconds": resp.elapsed_seconds,
            "wall_seconds": elapsed, "attempts": resp.attempts,
            "hit_count": len(resp.hits),
            "hits": [{"url": h.url, "title": h.title, "snippet": h.snippet[:200], "published_at": h.published_at, "provider": h.provider} for h in resp.hits],
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        }
        raw_rows.append(raw)

        relevant, date_eligible, reason = grade_relevant(case, resp.hits)
        grades.append({
            "case_id": case["id"], "arm": arm,
            "relevant": relevant, "date_eligible": date_eligible,
            "reason": reason, "answerable": case.get("answerable", True),
        })

    return raw_rows, norm_rows, grades, latencies


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--arm", default="S0,S1,S4")
    ap.add_argument("--corpus", default=str(SEARCH_EXPERIMENT_DIR / "corpus.jsonl"))
    args = ap.parse_args()

    cases = load_corpus(Path(args.corpus))
    if args.limit and args.limit < len(cases):
        # Interleave categories: take first N by round-robin per category
        cats = ["general_factual", "current_news", "technical_docs", "releases_repos", "named_website", "historical"]
        buckets = {c: [x for x in cases if x["category"] == c] for c in cats}
        picked = []
        idx = 0
        while len(picked) < args.limit:
            for c in cats:
                if idx < len(buckets[c]) and len(picked) < args.limit:
                    picked.append(buckets[c][idx])
            idx += 1
        cases = picked

    arms = [a.strip() for a in args.arm.split(",") if a.strip()]
    all_raw, all_grades = [], []
    measurements = {"arms": {}, "total_cases": len(cases), "timestamp_utc": datetime.now(timezone.utc).isoformat()}

    for arm in arms:
        print(f"Running {arm} on {len(cases)} cases...", flush=True)
        raw, _, grades, latencies = run_arm(cases, arm)
        all_raw.extend(raw)
        all_grades.extend(grades)
        # Metrics
        non_empty = sum(1 for r in raw if r["hit_count"] > 0)
        relevant = sum(1 for g in grades if g["relevant"])
        answerable = sum(1 for g in grades if g["answerable"])
        date_eligible = sum(1 for g in grades if g["date_eligible"])
        answerable_grades = [g for g in grades if g["answerable"]]
        rel_among = sum(1 for g in answerable_grades if g["relevant"])
        rel_rate = rel_among / len(answerable_grades) if answerable_grades else 0
        latencies_sorted = sorted(latencies)
        p50 = latencies_sorted[len(latencies_sorted) // 2] if latencies_sorted else 0
        p95 = latencies_sorted[int(len(latencies_sorted) * 0.95)] if latencies_sorted else 0
        failures = sum(1 for r in raw if r["status"] in ("timeout", "unavailable", "rate_limited"))
        measurements["arms"][arm] = {
            "cases": len(cases),
            "non_empty": f"{non_empty}/{len(cases)}",
            "relevant_among_answerable": f"{rel_among}/{len(answerable_grades)} ({rel_rate:.1%})",
            "date_eligible": f"{date_eligible}/{len(cases)}",
            "failures": failures,
            "p50_s": round(p50, 3),
            "p95_s": round(p95, 3),
            "avg_attempts": round(sum(r["attempts"] for r in raw) / max(1, len(raw)), 2),
        }
        print(f"  {arm}: {measurements['arms'][arm]}", flush=True)

    out_raw = SEARCH_EXPERIMENT_DIR / "raw_results.jsonl"
    out_grades = SEARCH_EXPERIMENT_DIR / "relevance_grades.jsonl"
    out_meas = SEARCH_EXPERIMENT_DIR / "measurements.json"
    # Append or overwrite? Overwrite for fresh run; append if file exists and --append flag not given = overwrite
    with open(out_raw, "w", encoding="utf-8") as f:
        for r in all_raw:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(out_grades, "w", encoding="utf-8") as f:
        for g in all_grades:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")
    out_meas.write_text(json.dumps(measurements, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {out_raw}, {out_grades}, {out_meas}")

    # Also write normalized_results.jsonl (mirrors raw hits for spec artifact)
    norm_path = SEARCH_EXPERIMENT_DIR / "normalized_results.jsonl"
    with open(norm_path, "w", encoding="utf-8") as f:
        for r in all_raw:
            f.write(json.dumps({"case_id": r["case_id"], "arm": r["arm"], "status": r["status"], "hits": r["hits"]}, ensure_ascii=False) + "\n")
    print(f"Wrote {norm_path}")


if __name__ == "__main__":
    main()
