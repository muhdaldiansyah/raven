# Finding-to-Test Mapping (F01-F10)

| ID | Severity | Location | Reproduction (this branch) | Status |
|----|----------|----------|-----------------------------|--------|
| F01 | P0 | `run_search_qualification.py grade_relevant()` `hits_terms >= max(1,min(2,len//2))` | test_eval_intent_requires_exact_identifier_not_topic_only | CONFIRMED |
| F02 | P0 | `if h.published_at` → date_eligible | test_eval_stale_must_not_be_within | CONFIRMED |
| F03 | P1 | `search_with_recovery()` last provider elapsed; runner p50/p95 from resp.elapsed | test_recovery_total_is_cumulative_not_last | CONFIRMED |
| F04 | P0 | `sufficient_evidence() len>=1` / `any published_at` | test_sufficiency_irrelevant_and_stale_must_be_rejected | CONFIRMED |
| F05 | P0 | `open(out_raw,"w")` overwrites | test_immutable_run_prevents_overwrite | CONFIRMED (repro writes to temp, original v1 untouched) |
| F06 | P1 | `YouComFreeProvider` direct tools/call, line SSE parse | test_mcp_is_error_and_id_match_and_multiline | CONFIRMED (no isError, no ID check, single-line split) |
| F07 | P0/P1 | `normalize_and_validate()` dedup only | test_normalize_rejects_unsafe_and_neutralizes | CONFIRMED (javascript/file OK? actually dedup only, URL validation only in adapter; adapter minimal) |
| F08 | ? | deadline/ cancellation | test_deadline_never_exceeded_and_cancellation_propagates | PARTIAL (remaining check exists, but blocking reads may bypass) |
| F09 | ? | `page_age` → `published_at` | test_page_age_semantics_preserved_not_trusted_as_publish | CONFIRMED (schema says Publication date, but provenance lost) |
| F10 | P0 | corpus all answerable, 38/14/8 lang, S1 yahoo small pilot | corpus-manifest comparison | CONFIRMED (0 unanswerable, language skew, quota) |

Each finding has failing-before / passing-after test in `tests/test_search_correctness.py`.
No finding assumed valid without reproduction.
