"""Search reliability diagnostic: no LLM, no workspace runtime, no hosted providers.

Part A runs Raven's production search path (`_execute_web_search`: isolated DDGS
worker, same timeouts) for every query from the baseline plus controlled
reference queries, in bounded repeated trials.

Part B runs DDGS in-process with `BaseSearchEngine.request` wrapped to record, per
engine attempt, the HTTP status, body size, parsed result count and any
exception. DDGS returns None for every non-200 response, so a block or rate
limit is otherwise indistinguishable from an empty result. Observation only.

    python3 iterations/011-failure-attribution/search_diag.py [--trials 2] [--engine-queries 6]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import statistics
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
BASELINE = ROOT / "iterations/010-qualification/runs/20261208T144856Z/results.jsonl"

# Controlled references: short entity queries, the same intents without the model's
# added year or question phrasing, and non-English variants.
REFERENCE = [
    ("ref-ceo", "Microsoft CEO"), ("ref-ceo-name", "Satya Nadella"),
    ("ref-llama", "llama.cpp"), ("ref-rfc9110", "RFC 9110"), ("ref-rfc2606", "RFC 2606"),
    ("ref-python-json", "python json module"), ("ref-python-history", "Python programming language history"),
    ("ref-linux", "Linux first release"), ("ref-wikipedia", "Wikipedia launch"),
    ("ref-node", "Node.js LTS"), ("ref-president-id", "presiden Indonesia"),
]


def baseline_queries():
    seen, rows = set(), []
    for line in BASELINE.open(encoding="utf-8"):
        record = json.loads(line)
        for search in record["searches"]:
            if search["query"] not in seen:
                seen.add(search["query"])
                rows.append((f"{record['case']}#t{record['turn']}", search["query"], search["status"],
                             len(search["urls"])))
    return rows


def part_a(queries, trials):
    from raven.tools.web_search import _execute_web_search
    attempts = []
    for trial in range(trials):
        for label, query in queries:
            started = time.monotonic()
            try:
                evidence = _execute_web_search(query)
                status, count, error = evidence.status, len(evidence.source_map), None
            except Exception as exc:  # recorded, never swallowed
                status, count, error = "exception", 0, f"{type(exc).__name__}: {exc}"
            attempts.append({"trial": trial + 1, "label": label, "query": query, "status": status,
                             "results": count, "seconds": round(time.monotonic() - started, 3), "error": error})
            print(f"A t{trial + 1} {status:13} n={count} {attempts[-1]['seconds']:6.2f}s  {query}", file=sys.stderr)
            time.sleep(1.0 + random.random())  # bounded, polite pacing
    return attempts


def part_b(queries):
    sys.path.insert(0, str(ROOT / ".raven" / "search-9.16.1"))
    import ddgs
    from ddgs import DDGS
    from ddgs.base import BaseSearchEngine
    from ddgs.engines import ENGINES

    original = BaseSearchEngine.request
    shared: list[dict] = []
    original_extract = BaseSearchEngine.extract_results

    def recording_extract(self, html_text):
        results = original_extract(self, html_text)
        shared.append({"engine": self.name, "parsed": len(results)})
        return results

    BaseSearchEngine.extract_results = recording_extract
    attempts = []
    try:
        engines = list(ENGINES["text"])
        for label, query in queries:
            # 1. Production configuration (auto), with per-engine visibility.
            shared[:] = []
            calls: list[dict] = []
            BaseSearchEngine.request = _recording(calls)  # engines run in DDGS threads: shared sink
            started = time.monotonic()
            try:
                with DDGS(timeout=5, verify=True) as client:
                    rows = client.text(query, region="us-en", safesearch="moderate", max_results=5, backend="auto")
                outcome, count = "ok", len(rows)
            except Exception as exc:
                outcome, count = f"{type(exc).__name__}: {str(exc)[:120]}", 0
            attempts.append({"mode": "auto", "label": label, "query": query, "outcome": outcome, "results": count,
                             "seconds": round(time.monotonic() - started, 3), "engine_calls": calls,
                             "parsed": list(shared)})
            print(f"B auto {count} {outcome[:40]:40} {[ (c['engine'], c['status_code'] or c['exception']) for c in calls]}  {query}", file=sys.stderr)
            time.sleep(1.0)
            # 2. Each engine alone, once.
            for name in engines:
                calls = []
                shared[:] = []
                BaseSearchEngine.request = _recording(calls)
                started = time.monotonic()
                try:
                    with DDGS(timeout=5, verify=True) as client:
                        rows = client.text(query, region="us-en", safesearch="moderate", max_results=5, backend=name)
                    outcome, count = "ok", len(rows)
                except Exception as exc:
                    outcome, count = f"{type(exc).__name__}: {str(exc)[:120]}", 0
                attempts.append({"mode": "engine", "engine": name, "label": label, "query": query, "outcome": outcome,
                                 "results": count, "seconds": round(time.monotonic() - started, 3),
                                 "engine_calls": calls, "parsed": list(shared)})
                print(f"B {name:11} {count} {outcome[:40]:40} {[c['status_code'] or c['exception'] for c in calls]}", file=sys.stderr)
                time.sleep(0.5 + random.random() / 2)
    finally:
        BaseSearchEngine.request = original
        BaseSearchEngine.extract_results = original_extract
    return {"ddgs_version": ddgs.__version__, "engines": engines, "attempts": attempts}


def _recording(sink):
    """Replacement for BaseSearchEngine.request that records every engine HTTP attempt."""
    def request(self, *args, **kwargs):
        started = time.monotonic()
        entry = {"engine": self.name, "status_code": None, "bytes": 0, "exception": None}
        try:
            resp = self.http_client.request(*args, **kwargs)
            entry.update(status_code=resp.status_code, bytes=len(resp.content or b""))
            return resp.text if resp.status_code == 200 else None
        except Exception as exc:
            entry["exception"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            raise
        finally:
            entry["seconds"] = round(time.monotonic() - started, 3)
            sink.append(entry)
    return request


def summarize(a, b, base):
    by_query = {}
    for row in a:
        q = by_query.setdefault(row["query"], {"label": row["label"], "statuses": [], "seconds": []})
        q["statuses"].append(row["status"])
        q["seconds"].append(row["seconds"])
    status_counts = {}
    for row in a:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
    engine_stats = {}
    for row in b["attempts"]:
        for call in row["engine_calls"]:
            key = call["engine"]
            stat = engine_stats.setdefault(key, {"calls": 0, "http_200": 0, "non_200": {}, "exceptions": 0})
            stat["calls"] += 1
            if call["exception"]:
                stat["exceptions"] += 1
            elif call["status_code"] == 200:
                stat["http_200"] += 1
            else:
                code = str(call["status_code"])
                stat["non_200"][code] = stat["non_200"].get(code, 0) + 1
    parsed_zero_on_200 = {}
    for row in b["attempts"]:
        for p in row["parsed"]:
            if p["parsed"] == 0:
                parsed_zero_on_200[p["engine"]] = parsed_zero_on_200.get(p["engine"], 0) + 1
    return {
        "production_status_counts": status_counts,
        "production_by_query": {q: {"label": v["label"], "statuses": v["statuses"],
                                    "median_seconds": round(statistics.median(v["seconds"]), 2)}
                                for q, v in by_query.items()},
        "engine_http_outcomes": engine_stats,
        "engine_200_but_zero_parsed": parsed_zero_on_200,
        "baseline": [{"label": l, "query": q, "status": s, "results": n} for l, q, s, n in base],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=2)
    parser.add_argument("--engine-queries", type=int, default=6)
    args = parser.parse_args()
    base = baseline_queries()
    queries = [(l, q) for l, q, _, _ in base] + REFERENCE
    started = time.time()
    a = part_a(queries, args.trials)
    # Part B: the baseline queries that failed plus a few references, bounded.
    failed = [(l, q) for l, q, s, _ in base if s != "ok"]
    ok = [(l, q) for l, q, s, _ in base if s == "ok"][:2]
    b = part_b((failed + ok + REFERENCE[:2])[: args.engine_queries + 4])
    out = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seconds": round(time.time() - started, 1),
           "config": {"trials": args.trials, "region": "us-en", "safesearch": "moderate", "max_results": 5,
                      "ddgs_timeout": 5, "worker_deadline": 10.0},
           "summary": summarize(a, b, base), "production_attempts": a, "engine_probe": b}
    (HERE / "search-diagnostics.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out["summary"]["production_status_counts"]), json.dumps(out["summary"]["engine_http_outcomes"]))


if __name__ == "__main__":
    main()
