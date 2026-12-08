# Provider Comparison — Correctness v1 (12-case paired, corrected evaluator)

| Arm | Intent (corrected) | Temporal / temporal denom | Joint | Non-empty | p50/p95 total wall | Attempts | Gate |
|-----|-------------------|---------------------------|-------|-----------|-------------------|----------|------|
| S0 ddgs (12) | 9/12 75% | 2/2 100% | 9/12 75% | 9/12 75% | 3.70 / 9.05 max 9.20 | 1.0 | Intent <90%, p95 <10 PASS latency but fails intent |
| S4 you (12) | 12/12 100% | 0/2 0% | 10/12 83% | 12/12 | 1.16 / 1.33 max 1.33 | 1.0 | Intent PASS, temporal FAIL (page_age outside today) |
| S5 ddgs→you (12) | 12/12 100% | 0/2 0% | 10/12 | 12/12 | 4.09 / 8.44 max 9.60 | 1.45 | Intent PASS, temporal FAIL, p95 PASS |
| S6 you→ddgs (12) | 7/12 58% | 0/2 0% | 6/12 | 7/12 | 2.89 / 9.47 max 10.45 | ~1.6 | Quota-confounded; not a fair ordering read |

Historical v1 (uncorrected) S0 58% lexical, S4 100% lexical, S5 85% — **invalid comparators** due to F01/F02/F03. Corrected run-001 is the only valid comparison.

Key insights:
* Intent: You.com 12/12 > DDGS 9/12 (paired, same queries).
* Temporal: DDGS 2/2 vs You 0/2 — You freshness=today does not guarantee today window; page_age often outside (see grades). Provider filter ≠ guarantee (F09).
* Latency now cumulative (F03): S5 p50 4.09s reflects DDGS-first cost, not just You 1.16s. Prior p50/p95 undercounted fallback.
* Sufficiency E3 prevents irrelevant/stale from blocking fallback (F04), but You temporal failures remain.
* S6 low is quota artifact (last arm, ~115 cumulative You calls since prior run exceed 100/day), not ordering inferiority.
* Overlap and quota: Jaccard earlier 0.15; providers complement but quota limits live comparison size.

Recommendation: You.com primary optional for intent, DDGS bounded fallback on temporal/ quota contexts is not yet proven valuable under E3; configurable ordering via RAVEN_SEARCH_PROVIDER, default unchanged.
