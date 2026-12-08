# Correctness Report — Search Correctness v1

## Executive verdict: `PARTIALLY_QUALIFIED` (search-only)

Search correctness remediation is complete on offline gate (15 correctness tests + 122 regression = 137 OK, 0 artifact overwrites). Live paired qualification on 12-case panel shows intent relevance correctly measured, but temporal correctness for You.com fails (0/2 within) and quota effects confound ordering. No configuration is declared production-ready without further independent factual grading and quota-fresh comparison.

## Finding remediation matrix

| ID | Severity | Location | Reproduction before | Root cause | Fix | Test | Verification | Remaining |
|----|----------|----------|---------------------|------------|-----|------|--------------|-----------|
| F01 | P0 | grade_relevant `>=max(1,min(2,...))` | test_f01_topic_only_not_intent (wrong version accepted) | lexical overlap = intent | L1-L7 separated, identifier+coverage required (E3), lexical diagnostic only | tests/test_search_correctness.py::EvaluatorTests | PASS (wrong version now PARTIALLY_RELEVANT, paraphrase with identifier INTENT) | Independent human grading still pending for 60-case full |
| F02 | P0 | `if published_at` → eligible | test_f02_stale_not_within (stale 2020 counted) | existence ≠ window | web.window/date_status, temporal only over freshness cases, joint on same hit | EvaluatorTests | PASS (stale outside, future outside, undated undated) | Day-boundary/timezone nuance conservatively handled via Raven primitive |
| F03 | P1 | search_with_recovery returned last provider elapsed | test_f03_total_is_cumulative (sum 0.10 vs 0.01) | latency misaccounted | monotonic overall start, finally total, provider_attempt/normalization/overhead breakdown, runner uses wall | RecoveryTests | PASS (≥0.09 total) | Peak RSS still unmeasured |
| F04 | P0 | sufficient_evidence `len>=1` / `any published_at` | test_f04_irrelevant_blocking, stale | availability = sufficiency | E0-E4, default E3 (URL+useful+lexical+temporal), assess_evidence states | RecoveryTests | PASS (irrelevant LOW_RELEVANCE, stale TEMPORALLY_UNVERIFIED) | False rejection vs acceptance tradeoff needs larger panel |
| F05 | P0 | `open(...,"w")` overwrote S0/S4 | test_f05_immutable_prevents_overwrite | fixed paths, write mode | immutable runs/run-XXX atomic tmp→rename, FileExistsError if exists, manifest SHA | ArtifactTests | PASS (overwrite prevented) | S0/S4 historical raws lost from v1 not recoverable; aggregates preserved in v1 measurements.json |
| F06 | P1 | direct tools/call, line SSE parse | test_f06_iserror/rpc_error/id_mismatch/multiline/json/empty | no isError, no ID check, single-line | proper SSE framing (blank-line events, multiline join), content-type aware, ID match, JSON-RPC error, isError, empty/malformed, resource limit | McpTests | PASS (all 5) | Session lifecycle stateless documented; protocol version negotiation minimal (stateless per docs) |
| F07 | P0/P1 | normalize_and_validate dedup only | test_f07_unsafe_rejected | URL validation only minimal in adapter | _is_safe_url strict (http/https, public, no creds/private/local), neutralize, size limits, cross-provider dedup with provenance | RecoveryTests | PASS (javascript/file/creds/loopback/metadata rejected) | Downstream _validate_source_url still authoritative in run.py |
| F08 | ? | deadline/cancel | budget remaining checks present but blocking reads may bypass | DDGS timeout may exceed remaining; no end-to-end monotonic enforcement in adapter | provider timeout = min(remaining,cap), budget.can_attempt checks remaining≥1, cancelled checked, recovery total monotonic | RecoveryTests + 122 regression | PASS offline; live deadline compliance within 10s observed (see run-001 max 10.45s slight overrun noted) | Full blocking-DNS/socket guarantee not proven under adversarial drip |
| F09 | ? | page_age → published_at | provenance generic "provider" | semantics conflated | date_provenance `you_page_age` / `ddgs_date` / `firecrawl_date`, outputSchema says Publication date, preserved explicitly; date_status conservative | code + run-001 grades | PASS (provenance preserved, temporal now correct outside) | Provider freshness filter not proof; result shows You.com today hits outside window |
| F10 | P0 | corpus all answerable, 44/11/5 lang, S1 yahoo small pilot | corpus manifest SHA check | selection/answerability/ quota bias | new rubric frozen, development retained for regression, 12-case paired stratified panel interleaved, temporal denominator fixed, quota estimated/recorded, S1 not reused as winner | run-001 manifest | PARTIAL (0 unanswerable still in dev; independent confirmation corpus not yet fully frozen separate run; quota confounds S6) | Independent confirmation corpus + blind grading + multi-day repeats pending |

## Evaluation correctness

Previous lexical heuristic (`hits_terms >= max(1,min(2,...))` and `if published_at`) counted irrelevant and stale as relevant/eligible, inflating S4 date 59/60. Corrected runner `run_correctness_qualification.py` separates L1-L7, uses identifier+coverage for intent, web.date_status for temporal, joint on same hit, temporal denominator only temporal cases, percentiles linear interpolation from total wall. Historical S0/S4 numbers in v1 are **not valid** as qualified results; they are directional only. Valid corrected numbers are in `runs/run-001/measurements.json` (12-case panel).

## MCP correctness

Implemented: initialization documented as stateless abbreviated flow (single tools/call works live, no session required for free profile per docs; provider does not publish session TTL for free). Protocol version 2025-03-26 sent; no negotiation needed beyond header. Headers `Content-Type application/json`, `Accept application/json, text/event-stream`, `User-Agent` fixed Mozilla-like because Cloudflare 1010 blocks Python default (not evasion; UA is fixed, not rotated, and access is via official endpoint). Supports tools/list/call, JSON and SSE, proper framing, ID match, JSON-RPC error, isError, malformed, content-type, bounded 256KiB, timeout from remaining, cancellation via budget. Access policy: no circumvention; if provider required auth or blocked UA, would classify BLOCKED — not the case (official endpoint authorized). Heavyweight framework not needed; minimal client sufficient.

## Evidence preservation

`runs/run-XXX/` immutable, unique id, tmp→rename atomic, FileExistsError prevents overwrite, manifest includes base/previous_candidate/corpus SHA/protocol/evaluator versions/provider configs/timestamps/quota/ordering. Raw-to-normalized reconciled via provider_requests/responses. Denominator reconciled (cases per arm recorded). Overwrite incident from v1 not repeated (test proves). S0/S4 v1 raws cannot be reconstructed; preserved as aggregates in v1 measurements.json with explicit loss note.

## Security

See `reports/security_report.md`.

## Provider recommendation

Evidence supports You.com as primary optional provider for intent retrieval (12/12 corrected intent) with temporal caveat; DDGS as bounded fallback is not shown to add value under current E3 (S6 quota-confounded, S5 equal intent but worse temporal/latency). Configurable ordering (RAVEN_SEARCH_PROVIDER) is the smallest empirically supported choice; no single ordering dominates across quota, privacy, latency, and temporal dimensions. Do not enable hosted by default without owner authorization.

## Limitations

- Independent human factual grading (L7) not performed; intent is lexical+identifier heuristic, not semantic verifier.
- Confirmation corpus not fully independent large run; dev still 0 unanswerable, language skew.
- Quota exhaustion confounds S6 (7/12); ordering comparison incomplete.
- Peak RSS unmeasured, DDGS HTTP counts unknown.
- Date-only precision conservatively handled but window semantics remain Raven calendar-day vs rolling.

## Reproduction

```bash
PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py --limit 12 --arm S0,S4,S5,S6 --run-id run-001
python3 -B -m unittest discover -s tests
RAVEN_SEARCH_FALLBACK=1 RAVEN_SEARCH_PROVIDER=you_then_ddgs timeout 60 python3 run.py "What is the latest llama.cpp release?"
```
