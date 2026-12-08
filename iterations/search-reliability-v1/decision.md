# Decision — Search Reliability v1 (final, 60-case dev)

Applied decision rules (Phase 17):

* **A** improved DDGS alone qualifies → **rejected**. S0 42/60 non-empty, 35/60 relevant 58.3% (CI 45.7–69.9%) < 90%, p95 12.68s > 10s.
* **B** one keyless hosted provider substantially improves → **accepted as candidate**. S4 You.com free 60/60 non-empty, 60/60 relevant 100% (CI 94–100%), p95 2.16s. Best observed.
* **C** two-provider fallback outperforms either alone → **rejected for DDGS-first ordering**. S5 DDGS→You.com 51/60 85% (CI ~73–92%) < 90% and < S4 alone. Explanation: mechanical sufficiency short-circuits on irrelevant DDGS hits. You.com-first (S6) would likely match S4 but is quota-blocked and flips default-hosted-dependency tradeoff; not selected as production default without owner approval.
* **D** You.com MCP complexity vs benefit → **not deferred**. Smallest correct client stdlib-only, complexity low, benefit high. Firecrawl deferred/BLOCKED (key required from VPN IP, no benefit measured).
* **E** circuit breaker without gain → **remove/not default**. Implemented, not enabled, no gain measured.
* **F** all keyless unreliable → rejected; You.com reliable on dev corpus.

Selected: **DDGS auto primary + optional bounded You.com free fallback** (DDGS-first, 1 extra attempt, shared 10s, 0 inference, `RAVEN_SEARCH_FALLBACK=1` opt-in, disabled by default). Firecrawl UNAVAILABLE. Circuit breaker experimental only. Verdict `PARTIALLY_QUALIFIED` pending per-hit factual audit, S6 quota, and owner approval for hosting. Simplest architecture supported = DDGS-only default plus gated You.com option; no new deps, no model-selected providers.
