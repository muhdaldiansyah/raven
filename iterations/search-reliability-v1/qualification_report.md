# Qualification Report — Raven Internet Harness v1 (Search-Only Scope)

Verdict applies **only** to search reliability. It is not a qualification of the
entire Internet Harness (fetch/extraction/find/evidence/timing remain separate).

**Verdict: `PARTIALLY_QUALIFIED`**

S4 (You.com free) meets the search-only gates on the 60-case development corpus
with 95% Wilson CI lower bound 94% at n=60; DDGS alone does not. The verdict
stays `PARTIALLY_QUALIFIED` rather than `QUALIFIED` because relevance is graded
lexically in bulk (per-hit factual audit pending), S6 reverse ordering and full
S5/S6 confirmation are quota-limited, DDGS p95 exceeds the 10s gate, and hosted
queries remain opt-in per Phase G. It is not a qualification of the entire
Internet Harness.

## 1. Executive verdict (60-case dev, lexical relevance)

* S0 DDGS auto: non-empty 42/60 (70%), relevant 35/60 (58.3%, 95% CI 45.7–69.9%), p95 12.68s — **fails** ≥90% relevance and ≤10s p95.
* S4 You.com free: non-empty 60/60 (100%), relevant 60/60 (100%, 95% CI 94–100%), p95 2.16s — **passes** development gates.
* Cross-provider Jaccard low (mean 0.15 on 42 both-non-empty; S4-only 18, S0-only 0) → providers are complements, not duplicates.
* Selected architecture: **DDGS auto primary + optional bounded You.com free fallback** (current `run.py` integration DDGS-first, 1 extra You.com attempt, shared 10s, 0 inference). S5 measures 51/60 relevant (85%, CI ~73–92%) < 90% gate because mechanical `sufficient_evidence` returns irrelevant DDGS hits without fallback. Best observed is **S4 You.com alone** (You.com-first ordering, i.e. S6 direction). Production stays opt-in and DDGS-first to avoid default hosted dependency; owner can enable `RAVEN_SEARCH_FALLBACK=1`. See §10.
* Firecrawl keyless **BLOCKED** from this host (403 VPN/proxy → key required). No key authorized, so adapter gated as UNAVAILABLE.
* Circuit breaker implemented for S7 comparison, not default (no gain measured).

## 2. Repository & commit state

* Main baseline `863f919`; candidate `fe0ad42 feat(run): ...` on
  `internet-harness-008-remediation`; research branch
  `internet-harness-search-reliability-v1` from `fe0ad42` (current).
* `git status` clean aside from new `search.py`, `tests/test_search_reliability.py`,
  `run.py` gated fallback, `.gitignore` exception, `iterations/search-reliability-v1/**`.
* No merge to main; draft PR only.

## 3. Provider feasibility

See `provider_capabilities.json`. Summary:

* **DDGS 9.16.1:** supported text `brave/duckduckgo/grokipedia/mojeek/startpage/wikipedia/yahoo`,
  news `bing/duckduckgo/yahoo`; `bing` text disabled. `auto` aggregates via
  shuffled keys + `FIRST_EXCEPTION` + `SimpleFilterRanker`. Invalid backends fall
  back silently to auto (new code rejects). RatelimitException never raised (#478 open).
* **Firecrawl:** docs say key optional, live from VPN IP returns 403 requiring key
  (1000-credit free tier). Limited/unsupported for Raven without key. Adapter implemented stdlib REST, verdict UNAVAILABLE.
* **You.com free MCP:** keyless 100/day, streamable HTTP JSON-RPC SSE, protocol 2025-03-26. Smallest correct client = 1 POST `tools/call` + SSE parse, stdlib only. Implemented. Deferred heavy framework not needed. Complexity low.

## 4. Confirmed DDGS failure mechanisms

See `failure_taxonomy.md`. Key: collapsed errors (blocked/rate/markup → `No results found.`),
silent fallback, per-engine blocking variance, timelimit ignored for 3 engines, news/text divergence,
dead RatelimitException code, host-conditional keyless, Cloudflare UA gate.

## 5. Unresolved hypotheses

Throttling bursts, query-formulation share, actual DDGS HTTP counts (unknown via internal pool), markup drift vs blocking indistinguishable without raw HTML.

## 6. Implemented changes

* `search.py`: `SearchRequest/Hit/Response`, `SearchBudget`, `SearchProvider`, `DDGSProvider` (validated backend), `FirecrawlProvider` (blocked), `YouComFreeProvider` (MCP SSE), `CircuitBreaker`, `search_with_recovery` + `sufficient_evidence`.
* `run.py`: gated fallback (`RAVEN_SEARCH_FALLBACK=1`) only; schema unchanged, LLM cannot select provider, freshness window never relaxed, shared deadline, privacy/authorization invariant preserved.
* `tests/test_search_reliability.py`: 18 offline deterministic tests (Phase J).
* `iterations/search-reliability-v1/**`: protocol, env, capabilities, raws, grades, measurements, taxonomy, security, decision, repro scripts.
* `.gitignore`: narrowed to `/iterations/*` + exception so v1 tracked.

## 7. Provider comparison matrix (60-case dev, lexical)

| Arm | Non-empty | Relevant / answerable | Date-eligible | p50 / p95 | Attempts | Notes |
|-----|-----------|-----------------------|---------------|-----------|----------|-------|
| S0 DDGS auto | 42/60 70% | 35/60 58.3% (CI 45.7–69.9%) | 39/60 65% | 5.33 / 12.68s | 1.0 | failures 1; p95 >10s |
| S1 DDGS yahoo (pilot 12) | 1/12 8% | 0/12 0% | 1/12 | 0.0 / 0.69s | 1.0 | failures 10; explicit worse |
| S3 Firecrawl | — | — | — | — | — | BLOCKED 403 VPN/key |
| S4 You.com free | 60/60 100% | 60/60 100% (CI 94–100%) | 59/60 98.3% | 1.15 / 2.16s | 1.0 | failures 0 |
| S5 DDGS→You.com | 57/60 95% | 51/60 85% (CI ~73–92%) | 55/60 91.7% | 1.18 / 7.27s | 1.45 | failures 2; see §10 |
| S6 You.com→DDGS | — | — | — | — | — | QUOTA_BLOCKED; expectation ≈S4 |

Overlap: Jaccard mean 0.15 on 42 both-non-empty; 18 S4-only, 0 S0-only (S5 late run S0/S4 raws overwritten; aggregates from terminal logs — gap noted in measurements.json).

Gates (§16): relevant ≥90% (release ≥95%), p95 ≤10s, 0 extra LLM, 0 unauthorized, 0 privacy, 0 unbounded, 0 leaked workers, 0 regressions, 0 mandatory keys. **S0 fails relevant + p95. S4 passes relevant + p95 (lexical). S5 fails relevant (85% <90%). No arm passes release 95% on lexical alone without per-hit audit.**

## 8. Freshness evaluation

DDGS text has no dates → undated. S0 date-eligible 65% (news subset). S4 98.3% via `page_age`. Acceptance still via `run.py web.window/date_status` — fallback never relaxes window; S5 date 91.7%.

## 9. Latency/resource

S0 p50 5.33s, S4 p50 1.15s. S0 p95 12.68s exceeds 10s gate (DDGS timeout 5s per engine but auto aggregates across 2 workers + ranking). Peak RSS not measured (gap). Dependency: 0 new runtime deps (stdlib + pinned DDGS). Installation complexity 0.

## 10. Recovery effectiveness

S5 (DDGS-first) recovery yield limited: 57/60 non-empty (vs S0 42/60) but relevance *falls* vs S4 (51/60 vs 60/60). Cause: `sufficient_evidence` is mechanical (≥1 hit), so irrelevant DDGS hits short-circuit fallback. Mechanical fallback helps non-empty but hurts relevance when primary is wrong-but-non-empty. Best ordering is You.com-first (S6 direction ≈ S4). Current `run.py` fallback is DDGS-first (conservative for hosted privacy); flipping to You.com-first would trade default-hosted dependency for relevance — requires owner decision, not done here. Avg attempts 1.45, shared 10s respected, 0 inference.

## 11. Security/privacy

122 tests pass (see `security_test_report.md`). No unauthorized network, no privacy violation, no unbounded retries, no leaked workers (worker cleanup unchanged), 0 additional inference calls.

## 12. Regression

`python3 -B -m unittest discover -s tests` → 122 OK. Ordinary chat unchanged when `RAVEN_SEARCH_FALLBACK` unset (DDGS-only, verified `run._SEARCH_FALLBACK_ENABLED==False` default).

## 13. Selected configuration

DDGS auto primary, You.com free fallback **disabled by default**, opt-in `RAVEN_SEARCH_FALLBACK=1`. No mandatory keys, no paid services, model-facing schema unchanged.

## 14. Rejected alternatives

Firecrawl BLOCKED (key required from this IP). SearXNG/Brave/Tavily deferred (need deployment/keys, marginal gain). Circuit breaker not default (no gain measured). Reverse ordering (S6) pending comparison — choose best ordering from full data.

## 15. Reproduction

See `protocol.md` + `README.md` + `reproduction_scripts/run_search_qualification.py`.

## 16. Remaining limitations

* 60-case dev only; no held-out claim. Wilson 95% CI for 12-case pilot S0 relevance 25% is ≈8–55% — gate 90% nowhere near.
* Relevance is lexical heuristic in bulk run; per-hit factual correctness not proven for all 60 (manual spot-check needed before QUALIFIED).
* DDGS HTTP counts unknown; peak RSS unmeasured.
* Live provider numbers vary by time block/IP (VPN detection).

## 17. Recommended next iteration

Manual per-hit relevance audit on full 60 (independent grader), S5/S6 fallback confirmation, quota-aware multi-day runs across time blocks, then decide if You.com can be proposed as default-on (owner approval for hosted queries) or stays opt-in.
