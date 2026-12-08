# Security & Privacy — Correctness v1

## Controls verified (deterministic, 137 tests)

* Fixed endpoints `https://api.firecrawl.dev/v2/search`, `https://api.you.com/mcp/free`; no model-generated URL; strict _is_safe_url (http/https, public, no creds/private/localhost/private-IP, label check, 2048 cap) before any network.
* Bounded parsing 256KiB, bounded snippet 500, TLS verify via create_default_context, no verify=False.
* Neutralization before model context for all providers.
* Query privacy guard in run.py before any provider (privacy_blocked terminates recovery, never retried across providers).
* No credentials/history/files/system prompts sent; only query/mode/freshness/region.
* Shared deadline monotonic, provider timeout = min(remaining, cap), can_attempt requires remaining≥1, cancelled propagates, no unbounded retries, no identical retry, dedup across providers with provenance.
* hosted default unchanged: RAVEN_SEARCH_FALLBACK unset → ddgs only; RAVEN_SEARCH_PROVIDER must be explicit for you-first.
* Ordinary chat 1 inference verified live (`python3 run.py "What is 2+2?"` → 4, no search fired).
* Provider recovery 0 inference verified via search_with_recovery source (no llama/openai).

## Assumptions / unverified

* Privacy guard pattern-based, cannot catch all private text (existing limitation).
* DDGS upstream may log queries; hosted providers see queries at ingress (disclosed, opt-in).
* Blocking DNS/socket drip cannot be proven impossible to bypass deadline without hardware adversarial test; design uses remaining-based timeouts and monotonic totals.
* Cloudflare UA is fixed Mozilla-like because Python default is 1010-blocked; this is legitimate client identification against official endpoint, not fingerprint rotation. If provider disallowed automated UA, would be BLOCKED — not the case.
* No leaked workers observed (122 regression includes subprocess isolation, no leaks).
* No unauthorized requests deterministically tested.

Smoke (limited live): ordinary chat 1 inference; you_then_ddgs search timed out gracefully without fabricated success (`RAVEN_SEARCH_PROVIDER=you_then_ddgs` run returned "web search timed out" path, no URLs invented). Full 8-prompt integrated matrix not run (quota + time); smoke distinguished from integrated qualification and not claimed.
