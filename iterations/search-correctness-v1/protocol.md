# Search Correctness v1 — Protocol

Mission: rigorously remediate evaluation defects F01-F10 and independently qualify
You.com-first vs DDGS-first without increasing model complexity or compromising security.

## Immutable runs
Each run has unique `run-XXX` id under `runs/run-XXX/`. No overwrites; runner must
fail if target dir exists. Manifest records base/candidate commit, corpus SHA-256,
protocol/evaluator versions, provider configs, timestamps, platform, quota, ordering,
denominators, skipped cases. Atomic publication via tmp dir + rename.

## Evaluator levels (no collapse)
L1 transport, L2 normalization, L3 topical, L4 intent, L5 temporal, L6 sufficiency, L7 factual.
Lexical overlap is diagnostic only. Labels per hit: IRRELEVANT, TOPICAL_ONLY,
PARTIALLY_RELEVANT, INTENT_RELEVANT, SUFFICIENT_EVIDENCE, UNDETERMINED.
Blind grading where practical; author does not silently relabel gold.

## Temporal
Reuse `web.window`/`web.date_status` after verification. Fields separate:
published_at, modified_at, retrieved_at, event_at, date_provenance, date_precision, date_status.
Date-only handled conservatively. Classification: within, outside, ambiguous, conflicting,
undated, not_applicable. Only temporal cases in denominator. Joint intent+freshness on same evidence.

## Latency
Monotonic total_search_wall_seconds = complete logical op (finally block). Also provider_attempt,
normalization, recovery overhead, worker startup/cleanup where measurable. Percentiles via one
method (linear interpolation, numpy-style). Include failures/timeouts. Distinguish provider vs
controller vs end-to-end answer latency.

## Evidence sufficiency policies
E0 count heuristic, E1 URL+useful content, E2 E1+lexical, E3 E2+temporal, E4 E3+identifier checks.
Select smallest with no unacceptable false-rejection increase. No inference for recovery.
States: EMPTY, INVALID, LOW_RELEVANCE, TEMPORALLY_UNVERIFIED, USABLE_CANDIDATE, PARTIAL.

## Provider configs
`ddgs`, `ddgs_then_you`, `you`, `you_then_ddgs` via `RAVEN_SEARCH_PROVIDER`.
Default unchanged until owner approval. Max 2 attempts, shared deadline, no inference,
no unauthorized, no privacy-retry, no identical retry, no intent relaxation, no window relaxation.

## Arms
S0 ddgs, S4 you, S5 ddgs_then_you, S6 you_then_ddgs. Identical queries, interleaved order,
timestamps per observation, same freshness window enforcement.

## Quota
You.com free 100/day verified; assume 0 remaining until proven. Estimate calls before run,
record planned vs actual, failures, unexecuted. Prefer smaller paired panel over incomplete large.

## Corpus
Retain 60-case dev for regression + separate independent confirmation corpus frozen before run.
Coverage EN/ID/MS, news/docs/releases/exact IDs/named/history/insufficient-evidence.
Sealed 150 holdout never opened.
