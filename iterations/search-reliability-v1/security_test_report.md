# Security & Privacy — Search Reliability v1

Preserves Raven AGENTS.md security boundaries: explicit permissions, execution limits,
no mandatory keys, no paid services, no inference dependence for recovery.

## Tests (offline deterministic, `tests/test_search_reliability.py`)

| Test | Result |
|------|--------|
| Successful normalized DDGS & alternative responses | PASS (14 hits validated, URL+dedup) |
| Empty provider responses | PASS (→ no_results, not success) |
| Malformed JSON / unexpected schemas | PASS (→ unavailable, never throws) |
| Invalid source URLs / duplicates | PASS (javascript:, file:, creds, loopback, metadata dropped; dup URL deduped) |
| Unsupported provider configuration | PASS (explicit `unsupported_backend:*` not silent auto) |
| HTTP 401/403/429/500 | PASS (403→unavailable, 429→rate_limited, 500→unavailable) |
| Provider timeout | PASS (→ timeout) |
| Worker cancellation | PASS (budget.cancel() prevents attempt, KeyboardInterrupt propagates) |
| Oversized responses | PASS (cap 256 KiB, → unavailable) |
| Provider quota exhaustion | PASS (You.com 429 → rate_limited, Firecrawl 429 → rate_limited) |
| Mechanical fallback | PASS (DDGS no_results → You.com ok) |
| Identical retry prevention | PASS (same provider not retried) |
| Shared deadline exhaustion | PASS (expired budget → 0 attempts) |
| Privacy-blocked query | PASS (privacy_blocked terminates, never retried across providers) |
| Stale / missing / conflicting dates | PASS (undated → not sufficient for freshness) |
| No provider available | PASS (→ unavailable/no_provider_available) |
| No unauthorized external request | PASS (endpoints hardcoded `api.firecrawl.dev/v2/search`, `api.you.com/mcp/free`; no model-supplied URL) |
| No additional model inference for recovery | PASS (search_with_recovery imports no model client) |

Existing regression: `python3 -B -m unittest discover -s tests` → **122 passed** (104 previously + 18 new). No regression introduced.

## Privacy Invariants (enforced)

* Query privacy validation (`_privacy_block_reason`) runs in `run.py` **before** any provider call. `search.py` providers assume pre-validated queries; controller terminates on `privacy_blocked` without fallback.
* No credentials/private URLs, full conversation history, local files, or system prompts are sent. Only the single `query`, `mode`, `freshness`, `region` are forwarded.
* Fixed, verified endpoints; TLS verified via `ssl.create_default_context()`; no `verify=False`; bounded parsing (`MAX_RESPONSE_BYTES=256 KiB`).
* No arbitrary model-generated provider endpoints: `DDGSProvider` validates backend against `ENGINES`, `FirecrawlProvider`/`YouComFreeProvider` hardcode endpoint strings. No `eval`/`exec`.
* Source URL authorization preserved: hits are normalized via `run.py _validate_source_url` (and adapter-level http/https + no-creds + no-localhost check) before entering evidence store at `web.Store`.
* Prompt-injection protections preserved: hits neutralized via `web.neutralize` (control chars, chat-template tokens, `[INST]`), evidence budget enforced.
* Restriction after untrusted exposure: `exposed_external` still blocks new searches after `web_fetch`. Fallback does **not** bypass this.
* Alternative hosted providers disabled by default (`RAVEN_SEARCH_FALLBACK` unset → DDGS-only). No keys required. No background workers. No unbounded threads (DDGS concurrency ≤2, recovery concurrency=1).

## Live-test privacy

Only public, non-sensitive queries used (60-case dev corpus). No hospital/company/patient/database information transmitted. Queries are public factual/discovery, no credentials.

## Limitations

* Privacy guard is pattern-based; cannot recognize all private text (documented in README).
* DDGS upstream may log queries plateform-side; same as existing baseline — no regression.
* Hosted providers (You.com/Firecrawl) see queries at their ingress; disclosed, gated behind enablement, not default.
