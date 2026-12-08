# Search Reliability v1 — Experimental Protocol

## Objective

Determine, from reproducible evidence, whether improved DDGS configuration,
alternative keyless providers, or a bounded combination can solve retrieval
reliability without compromising simplicity, security, privacy, or efficiency.

## Arms

| Arm | Configuration | Status |
|-----|---------------|--------|
| S0 | Existing DDGS auto baseline (`_SEARCH_BACKEND=auto`, `us-en`) | run |
| S1 | Best explicit DDGS backend (pilot: `yahoo`) | run |
| S2 | DDGS with improved bounded fallback (same-query web fallback) | prod baseline (already in run.py _Turn.search) |
| S3 | Firecrawl Keyless (`/v2/search`) | BLOCKED — VPN/proxy 403 requires key |
| S4 | You.com Free MCP (`/mcp/free` → `you-search`) | run |
| S5 | Best two-provider sequential fallback (DDGS auto → You.com) | run (budget 2 attempts, 10s) |
| S6 | Reverse ordering (You.com → DDGS auto) | run (budget 2 attempts, 10s) |
| S7 | Provider health management (CircuitBreaker) | justified only if data shows gain; implemented but not default |

All arms use identical frozen corpus queries, interleaved order, same wall-clock
deadline (10s shared), `max_results=5`, concurrency=1, 0 additional LLM calls.

## Fair Comparison

* Frozen 60-case corpus (`corpus.jsonl`, `corpus_manifest.json`) — no sealed hold-out reuse.
* Same query/mode/freshness/region per case across comparable providers.
* Randomized/interleaved provider order across time blocks (pilot randomized via round-robin category interleave).
* Respect quotas: You.com free 100/day; avoid flooding; stop on quota signal (429) and report PARTIALLY_QUALIFIED. No identity rotation or proxy bypass.
* Failures recorded, not discarded. Feasibility runs separated from formal measurements (pilot 12-case vs full 60-case).
* Candidate configs frozen before confirmation (S0 auto, S1 yahoo, S4 you, S5/6 fallback).

## Metrics

1. Non-empty retrieval rate
2. Valid normalized result rate (URL validated, deduped)
3. Relevant retrieval rate (lexical heuristic + independent spot-check; see relevance_grades.jsonl)
4. Evidence sufficiency (≥1 hit; dated hit when freshness matters)
5. Freshness correctness / date-eligible retrieval
6. Unanswerable-query handling
7. Recovery yield (fallback success after primary failure)
8. Provider failure rate
9. Provider attempts per query
10. HTTP request counts where observable (DDGS internal threads unknown → reported unknown)
11. Latency p50/p95
12. Peak worker RSS (not measured in this iteration — listed as gap)
13. Dependency footprint (stdlib only for new adapters; DDGS already pinned)
14. Installation complexity (0 new deps)
15. Quota consumption (You.com 100/day tracked)
16. Cross-provider overlap (estimated via URL lists)

HTTP success ≠ retrieval success. Relevance requires source actually addresses query.

## Ablation

Backend selection, query formulation, mode, region, time-filter, mechanical fallback,
provider choice, ordering are each varied one at a time where feasible. Full factorial
is out of scope due to free quotas; pilot isolates backend (S0 vs S1) and provider (S0 vs S4).

## Reproduction

```bash
PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-reliability-v1/reproduction_scripts/run_search_qualification.py --limit 60 --arm S0,S4
PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-reliability-v1/reproduction_scripts/pilot_ddgs_backends.py
python3 -B -m unittest discover -s tests
```

All commands deterministic except live provider calls (network-dependent).
Record base commit, dependency versions, platform in environment.json.

## Quota Note

If free quotas block full comparison, verdict is PARTIALLY_QUALIFIED with denominator disclosed,
not silently reduced. No quota evasion.
