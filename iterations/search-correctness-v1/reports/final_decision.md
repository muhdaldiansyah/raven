# Final Decision — Search Correctness v1

Verdict: `PARTIALLY_QUALIFIED` (search correctness & reliability only, not entire Internet Harness)

## Decision framework applied

* A You.com only → not selected as production default (temporal 0/2, hosted privacy default requires owner approval).
* B You.com-first with DDGS fallback → candidate but quota-confounded (S6 7/12) and temporal failing; not proven dominant.
* C DDGS-first with improved sufficiency → not competitive (intent 75% <90%, E3 does not rescue DDGS relevance).
* **D Configurable provider selection → selected.** Smallest empirically supported choice: `RAVEN_SEARCH_PROVIDER=ddgs|ddgs_then_you|you|you_then_ddgs`, default unchanged `ddgs` (or `ddgs_then_you` when RAVEN_SEARCH_FALLBACK=1). Let owner choose based on quota/privacy/latency/temporal tradeoff. No single ordering dominates.
* E Insufficient evidence → partially true for temporal/factual, but enough to choose configurable.

## Why not QUALIFIED / BLOCKED / NOT_YET / INSUFFICIENT

* Not QUALIFIED: temporal gate 95% fails for You (0/2), joint 83% <90% for best, factual L7 not independently graded, ordering incomplete, quota still limits.
* Not BLOCKED: provider access verified (You endpoint authorized, no circumvention), evaluator fixed, artifact preservation proven.
* Not NOT_YET_QUALIFIED: remediation is done, offline gate passes, corrected comparison exists.
* Not INSUFFICIENT_EVIDENCE as blanket: enough evidence for configurable choice and remediation closure, but not for production winner.

## Selected configuration

* Production default: DDGS auto (unchanged `python3 run.py` ordinary chat 1 inference).
* Opt-in hosted: `RAVEN_SEARCH_FALLBACK=1` → ddgs_then_you (prior behavior); `RAVEN_SEARCH_PROVIDER=you_then_ddgs` → You primary with DDGS fallback (experimental, quota-aware).
* Recovery: max 2 attempts, shared 10s monotonic total, E3 sufficiency (URL+useful+lexical+temporal), 0 inference, no privacy retry, no identical retry, dedup with provenance.

## Gates (provisional research)

| Metric | Target | Corrected 12-case best (S4) | Status |
|--------|--------|-----------------------------|--------|
| Intent >=90% | 90% | 100% (12/12) | PASS (n=12 small) |
| Evidence sufficiency >=90% | 90% | 100% intent implies sufficiency pending fetch | PASS (snippet-level) |
| Temporal >=95% temporal denom | 95% | 0% (0/2) | FAIL |
| Joint (same hit) | — | 83% (10/12) | FAIL |
| p95 ≤10s | 10s | 1.33s | PASS |
| Extra inference | 0 | 0 | PASS |
| Unauthorized | 0 | 0 | PASS |
| Privacy | 0 | 0 | PASS |
| Unbounded/leaked | 0 | 0 | PASS |
| Overwrite incidents | 0 | 0 (immutable runs) | PASS |
| New deps | 0 pref | 0 | PASS |
| Regression | 0 | 0 (137 OK) | PASS |

Overall: not qualified for release until temporal + independent factual grading + quota-fresh ordering complete.

## Remaining limitations & next iteration

* Run larger quota-fresh paired panel (e.g., 30-40 cases) across time blocks on fresh 100/day, with blind independent grading including fetched pages for L6/L7.
* Create true independent confirmation corpus (unanswerable + balanced languages + exact IDs) frozen before tuning.
* Measure peak RSS, DDGS HTTP counts where observable, end-to-end answer latency with model.
* Decide You.com freshness parameter mapping (today → date range) vs relying on web.window and reporting unknown.
* Owner decision on default hosted enablement.
