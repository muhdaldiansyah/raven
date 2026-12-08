# Failure Taxonomy — Search Reliability v1

Distinguished conservatively; never infer rate-limit from empty results alone.

| Code | Meaning | How to confirm | Example in this iteration |
|------|---------|----------------|---------------------------|
| provider_failure | Confirmed provider HTTP/exception failure | DDGSException/TimeoutException with non-empty message, HTTP 4xx/5xx payload, malformed JSON | Brave 429, DuckDuckGo 202-empty |
| provider_no_results | Provider-reported no results (empty rows) without exception | `rows == []` or `No results found.` with 200 empty | DDGS auto on 8/12 pilot cases returned 0 hits (valid empty) |
| timeout | Wall-clock or per-request timeout exceeded | TimeoutException or `timed out` in err, deadline expired | DDGS auto `timelimit=w` 7.45s (near deadline) |
| rate_limited | Confirmed 429 / RatelimitException | HTTP 429 JSON or RatelimitException raised | *Never observed* — RatelimitException never raised in 9.16.1 (#478); You.com 429 not hit |
| invalid_response | Malformed JSON / unexpected schema | bounded_json fails, schema missing `success`/`results` | Firecrawl `success:false` from VPN block |
| irrelevant_results | Non-empty but on-topic miss | Lexical relevance grade false | S1 yahoo 1/12 non-empty but 0% relevant (hits missed query intent) |
| undated_results | Hits present, publication date missing | `published_at is None` | DDGS text hits have no date (date always empty for text engines) |
| stale_results | Dated hits outside freshness window | `date_status == outside` per web.window() | DDGS auto timelimit=d returned undated/old hits |
| normalization_failure | Raw rows present, 0 valid hits after URL/dedup checks | `normalization_no_hits` | bing `aclick` URLs filtered in _validate_source_url |
| unknown_failure | Unclassified | catch-all `unavailable` | Firecrawl VPN 403 (classified unavailable) |

## Confirmed Mechanisms

1. **Collapsed error reporting (DDGS):** Blocked, rate-limited, and markup-drift empties all collapse to `DDGSException: No results found.` (#498, #478). Caller cannot distinguish — primary reliability blocker.
2. **Silent backend fallback:** Invalid `backend` names log a warning and retry as `auto` (observed: `backend=nonexistent_backend_xyz` returned 2 rows). `bing` (disabled) likewise falls back to wikipedia. New `DDGSProvider` rejects unsupported backends instead.
3. **Per-engine blocking variance:** Brave/duckduckgo fail fast (0.3s with 0 rows) while yahoo/wikipedia succeed on same query; auto aggregates but ranking (SimpleFilterRanker wikipedia-top) can surface irrelevant wikipedia even when web results exist.
4. **Timelimit ignored:** `mojeek`, `wikipedia`, `grokipedia` ignore `timelimit` (#include in provider_capabilities). Freshness gating must be enforced by Raven `date_status`, not provider filter alone. Pilot: `timelimit=w` on text returned empty, `timelimit=d` returned junk.
5. **News vs text divergence:** News returns `url`+`date`+`source`; text returns `href`+`body`+no date. Runner normalizes both via `href or url`, `body or description or snippet`.
6. **RatelimitException dead code:** Never raised in 9.16.1; `run.py` catch for it never fires; `rate_limited` status unreachable via DDGS. Must not claim rate-limit from empty.
7. **Host conditional keyless (Firecrawl):** VPN/proxy IP gets 403 requiring key even though docs say keyless works elsewhere. Must classify as BLOCKED not provider failure.
8. **Cloudflare UA gate (You.com):** Default `Python-urllib` UA triggers 1010 `browser_signature_banned`. Fixed browser UA succeeds. Integration must hardcode that UA.

## Unresolved Hypotheses

* Provider throttling after bursts — not reproduced; empty rates similar across time blocks in pilot.
* Query formulation contribution — not isolated; all pilot queries are keyword-phrased, model-generated phrasing not evaluated.
* Actual upstream HTTP count under auto — unknown (internal thread pool + dedup by provider string). Cannot claim hard network bound.
* HTML markup drift vs blocking for mojeek/startpage — both 200-empty in pilot, indistinguishable without raw HTML capture (not captured to preserve privacy).
