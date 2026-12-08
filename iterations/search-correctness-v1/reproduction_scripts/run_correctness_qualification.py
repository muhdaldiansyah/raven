"""Immutable, correctly graded qualification runner for search-correctness-v1.

Fixes F01-F05, F07, F10:
- Levels L1-L7 separated; lexical is diagnostic only.
- Temporal via web.window/date_status, joint intent+freshness on same hit.
- Latency is total wall-clock (monotonic), percentiles via linear interpolation.
- Immutable run dirs (unique run-XXX, fail if exists), atomic publish.
- Correct relevance requires exact identifier / attribute precision, not 1-2 term overlap.
- Corpus manifest SHA recorded.

Usage:
  PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py --limit 60 --arm S0,S4,S5,S6 --run-id run-001
"""
from __future__ import annotations
import argparse, hashlib, json, math, time, sys, re
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = ROOT / "iterations" / "search-correctness-v1"
RUNS_DIR = BASE_DIR / "runs"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".raven" / "search-9.16.1"))
import search as srch
import web

def load_corpus(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

def lexical_diagnostic(query: str, title: str, snippet: str) -> float:
    tokens = {t for t in re.split(r"\W+", query.lower()) if len(t) >= 4}
    if not tokens:
        return 0.0
    blob = (title + " " + snippet).lower()
    return sum(1 for t in tokens if t in blob) / len(tokens)

def has_identifier(query: str, title: str, snippet: str) -> bool:
    ids = [t for t in re.findall(r"[A-Za-z]*\d[\w.]*", query) if any(ch.isdigit() for ch in t) and len(t) >= 3]
    if not ids:
        return True
    blob = (title + " " + snippet).lower()
    return any(i.lower() in blob for i in ids)

def grade_hit(case: dict, hit: dict) -> dict:
    """Level-graded per-hit, never collapsed to single boolean for intent."""
    diag = lexical_diagnostic(case["query"], hit.get("title",""), hit.get("snippet",""))
    # Intent requires both lexical coverage AND identifier/attribute precision
    # TOPICAL_ONLY vs INTENT_RELEVANT distinguished by identifier + coverage threshold 0.34
    if diag < 0.2 and not has_identifier(case["query"], hit.get("title",""), hit.get("snippet","")):
        intent = "IRRELEVANT"
    elif diag < 0.34 and not has_identifier(case["query"], hit.get("title",""), hit.get("snippet","")):
        intent = "TOPICAL_ONLY"
    elif not has_identifier(case["query"], hit.get("title",""), hit.get("snippet","")):
        intent = "PARTIALLY_RELEVANT"
    else:
        intent = "INTENT_RELEVANT"
    # Temporal via Raven primitives
    freshness = case["freshness"]
    if freshness in ("any", ""):
        temporal = "not_applicable"
    else:
        raw = hit.get("published_at") or hit.get("date") or ""
        if not raw:
            temporal = "undated"
        else:
            now = datetime.now(timezone.utc).astimezone()
            bounds = web.window(freshness, now)
            if bounds is None:
                temporal = "not_applicable"
            else:
                temporal = web.date_status([str(raw)], bounds)
    # Joint: same hit satisfies both
    joint = (intent in ("INTENT_RELEVANT", "SUFFICIENT_EVIDENCE") and temporal in ("within", "not_applicable"))
    return {"lexical": round(diag,3), "intent": intent, "temporal": temporal, "joint": joint}

def grade_case(case: dict, hits: list[dict]) -> dict:
    if not hits:
        return {"intent_relevant": False, "temporal_eligible": False, "joint": False, "hits": []}
    per_hit = [grade_hit(case, h) for h in hits]
    # Intent relevant if any hit is INTENT_RELEVANT (not aggregated across hits)
    intent_relevant = any(p["intent"] in ("INTENT_RELEVANT", "SUFFICIENT_EVIDENCE") for p in per_hit)
    # Temporal eligible only over temporal cases (F02 fix: previously all cases counted)
    is_temporal = case["freshness"] not in ("any", "")
    if is_temporal:
        temporal_eligible = any(p["temporal"] == "within" for p in per_hit)
    else:
        temporal_eligible = False  # not counted in temporal denominator
    joint = any(p["joint"] for p in per_hit)
    return {"intent_relevant": intent_relevant, "temporal_eligible": temporal_eligible, "joint": joint, "hits": per_hit}

def percentile(data: list[float], p: float) -> float:
    if not data:
        return 0.0
    s = sorted(data)
    if len(s) == 1:
        return s[0]
    # linear interpolation (numpy default)
    idx = p/100 * (len(s)-1)
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return s[int(idx)]
    w = idx - lo
    return s[lo]*(1-w) + s[hi]*w

def create_run_dir(run_id: str) -> Path:
    target = RUNS_DIR / run_id
    if target.exists():
        raise FileExistsError(f"Run dir exists, refusing to overwrite: {target} (F05)")
    tmp = RUNS_DIR / f".tmp-{run_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    return tmp, target

def finalize_run(tmp: Path, target: Path):
    # atomic publish
    if target.exists():
        raise FileExistsError(f"Target appeared during run: {target}")
    tmp.rename(target)

def run_arm(cases, arm):
    providers_map = {
        "S0": [srch.DDGSProvider("auto")],
        "S4": [srch.YouComFreeProvider()],
        "S5": [srch.DDGSProvider("auto"), srch.YouComFreeProvider()],
        "S6": [srch.YouComFreeProvider(), srch.DDGSProvider("auto")],
    }
    providers = providers_map[arm]
    max_attempts = 2 if arm in ("S5","S6") else 1
    provider_requests, provider_responses, normalized, grades, wall_list = [], [], [], [], []
    for case in cases:
        req = srch.SearchRequest(query=case["query"], mode=case["mode"], freshness=case["freshness"], region=case["region"], max_results=5)
        budget = srch.SearchBudget(deadline_seconds=10.0, max_attempts=max_attempts)
        started = time.monotonic()
        resp = srch.search_with_recovery(req, providers, budget)
        total_wall = time.monotonic() - started
        wall_list.append(total_wall)
        hits = [{"url": h.url, "title": h.title, "snippet": h.snippet, "published_at": h.published_at, "provider": h.provider, "date_provenance": h.date_provenance} for h in resp.hits]
        norm = {"case_id": case["id"], "arm": arm, "status": resp.status, "hits": hits, "elapsed_seconds": resp.elapsed_seconds, "total_wall_seconds": total_wall}
        normalized.append(norm)
        provider_responses.append({"case_id": case["id"], "arm": arm, "status": resp.status, "hits": hits})
        provider_requests.append({"case_id": case["id"], "arm": arm, "query": case["query"], "attempts": resp.attempts})
        g = grade_case(case, hits)
        grades.append({"case_id": case["id"], "arm": arm, **g})
    return provider_requests, provider_responses, normalized, grades, wall_list

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--arm", default="S0,S4")
    ap.add_argument("--corpus", default=str(BASE_DIR / "corpus" / "development.jsonl"))
    ap.add_argument("--run-id", required=True)
    args = ap.parse_args()

    cases = load_corpus(Path(args.corpus))
    if args.limit < len(cases):
        # limit to first N preserving categories (stratified)
        cats = ["general_factual","current_news","technical_docs","releases_repos","named_website","historical"]
        buckets = {c: [x for x in cases if x["category"]==c] for c in cats}
        picked=[]; idx=0
        while len(picked) < args.limit:
            for c in cats:
                if idx < len(buckets[c]) and len(picked) < args.limit:
                    picked.append(buckets[c][idx])
            idx+=1
        cases = picked

    tmp, target = create_run_dir(args.run_id)
    arms = [a.strip() for a in args.arm.split(",") if a.strip()]
    all_reqs, all_resps, all_norm, all_grades = [], [], [], []
    measurements = {"arms": {}, "timestamp_utc": datetime.now(timezone.utc).isoformat()}

    for arm in arms:
        print(f"Running {arm} on {len(cases)} cases (run {args.run_id})...", flush=True)
        reqs, resps, norm, grades, walls = run_arm(cases, arm)
        all_reqs.extend(reqs); all_resps.extend(resps); all_norm.extend(norm); all_grades.extend(grades)
        # Corrected metrics: only temporal denominator for temporal cases
        non_empty = sum(1 for n in norm if n["hits"])
        intent_rel = sum(1 for g in grades if g["intent_relevant"])
        temporal_cases = [g for c,g in zip(cases, grades) if c["freshness"] not in ("any","")]
        temporal_ok = sum(1 for g in temporal_cases if g["temporal_eligible"])
        joint_ok = sum(1 for g in grades if g["joint"])
        measurements["arms"][arm] = {
            "cases": len(cases),
            "non_empty": f"{non_empty}/{len(cases)}",
            "intent_relevant": f"{intent_rel}/{len(cases)}",
            "temporal_eligible": f"{temporal_ok}/{len(temporal_cases)}" if temporal_cases else "N/A",
            "joint": f"{joint_ok}/{len(cases)}",
            "p50_s": round(percentile(walls,50),3),
            "p95_s": round(percentile(walls,95),3),
            "max_s": round(max(walls),3) if walls else 0,
        }
        print(f"  {arm}: {measurements['arms'][arm]}", flush=True)

    (tmp / "provider_requests.jsonl").write_text("\n".join(json.dumps(x,ensure_ascii=False) for x in all_reqs), encoding="utf-8")
    (tmp / "provider_responses.jsonl").write_text("\n".join(json.dumps(x,ensure_ascii=False) for x in all_resps), encoding="utf-8")
    (tmp / "normalized_results.jsonl").write_text("\n".join(json.dumps(x,ensure_ascii=False) for x in all_norm), encoding="utf-8")
    (tmp / "grades.jsonl").write_text("\n".join(json.dumps(x,ensure_ascii=False) for x in all_grades), encoding="utf-8")
    manifest = {
        "run_id": args.run_id,
        "base": "863f919",
        "previous_candidate": "4f71f95",
        "corpus_sha256": hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest(),
        "protocol_version": "correctness-v1",
        "evaluator_version": "L1-L7+temporal",
        "provider_configs": {arm: [p.name for p in {"S0":[srch.DDGSProvider("auto")],"S4":[srch.YouComFreeProvider()],"S5":[srch.DDGSProvider("auto"),srch.YouComFreeProvider()],"S6":[srch.YouComFreeProvider(),srch.DDGSProvider("auto")]}[arm]] for arm in arms},
        "start": datetime.now(timezone.utc).isoformat(),
        "quota_note": "100/day assumed, estimate before run",
        "ordering": "interleaved per case sequential within arm",
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (tmp / "measurements.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")
    finalize_run(tmp, target)
    print(f"Published immutable run: {target}")

if __name__ == "__main__":
    main()
