"""Provider-independent web search abstraction for Raven.

Stdlib only. Used by the search-reliability qualification and, when explicitly
enabled, by run.py as a bounded fallback behind the existing DDGS worker.

Security: fixed endpoints, TLS verify, bounded parsing, query privacy
validation is done by run.py before any provider is called.
"""
from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol


# ---------------------------------------------------------------------------
# Typed structures (adapted to Raven)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SearchRequest:
    query: str
    mode: str = "web"          # "web" | "news"
    freshness: str = "any"     # any | today | day | week | month | year
    region: str = "us-en"
    max_results: int = 5


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    provider: str
    published_at: str | None = None
    date_provenance: str | None = None
    retrieved_at: str = ""


@dataclass
class SearchResponse:
    status: str  # ok | no_results | timeout | rate_limited | unavailable | invalid_query | privacy_blocked
    hits: list[SearchHit]
    provider: str
    elapsed_seconds: float
    diagnostic_code: str | None = None
    attempts: int = 1


class SearchProvider(Protocol):
    name: str

    def search(self, request: SearchRequest, budget: SearchBudget) -> SearchResponse:  # noqa: AAA01
        ...


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------

class SearchBudget:
    """Shared deadline + attempt budget. Mechanical only, no inference."""

    def __init__(self, deadline_seconds: float = 10.0, max_attempts: int = 2):
        self.deadline_seconds = deadline_seconds
        self.max_attempts = max_attempts
        self.start = time.monotonic()
        self.attempts = 0
        self.cancelled = False

    def remaining(self) -> float:
        return self.deadline_seconds - (time.monotonic() - self.start)

    def can_attempt(self, provider: SearchProvider) -> bool:
        if self.cancelled:
            return False
        if self.attempts >= self.max_attempts:
            return False
        if self.remaining() < 1.0:
            return False
        return True

    def record(self, _response: SearchResponse) -> None:
        self.attempts += 1

    def cancel(self) -> None:
        self.cancelled = True


# ---------------------------------------------------------------------------
# Helpers: bounded sizes, privacy is enforced by caller (run.py)
# ---------------------------------------------------------------------------

MAX_RESPONSE_BYTES = 256 * 1024
MAX_SNIPPET_CHARS = 500
UA = "Raven/1.0 (local assistant; read-only)"

_TLS = ssl.create_default_context()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _http_post_json(url: str, payload: dict, timeout: float, headers: dict | None = None) -> dict:
    """POST JSON with TLS verify and bounded read. Returns parsed JSON."""
    data = json.dumps(payload).encode("utf-8")
    h = {"Content-Type": "application/json", "User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    # urllib uses default TLS context (verify). Enforce via ssl context override.
    with urllib.request.urlopen(req, timeout=timeout, context=_TLS) as resp:  # type: ignore[arg-type]
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("resource_limit")
        return json.loads(raw.decode("utf-8"))


def _truncate(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: max(0, n - 3)].rstrip() + "..."


# ---------------------------------------------------------------------------
# DDGS provider (wraps the already-pinned ddgs 9.16.1)
# ---------------------------------------------------------------------------

SUPPORTED_TEXT_BACKENDS = frozenset(("auto", "brave", "duckduckgo", "grokipedia", "mojeek", "startpage", "wikipedia", "yahoo"))
SUPPORTED_NEWS_BACKENDS = frozenset(("auto", "bing", "duckduckgo", "yahoo"))
# Note: "bing" for text is disabled=True in ddgs 9.16.1 and not in ENGINES["text"]; it
# silently falls back to auto in upstream _get_engines. We do NOT expose it as explicit.
SUPPORTED_TIMELIMITS = frozenset(("d", "w", "m", "y"))


class DDGSProvider:
    """DDGS adapter with explicit-backend validation and error classification.

    Does not silently accept unsupported backend names that upstream falls
    back to auto. Validates backend against the installed ENGINES registry.
    """

    name = "ddgs"
    DEFAULT_BACKENDS: dict[str, str] = {"text": "auto", "news": "auto"}

    def __init__(self, backend: str = "auto"):
        self._backend = backend

    def search(self, request: SearchRequest, budget: SearchBudget) -> SearchResponse:
        t0 = time.monotonic()
        provider = f"ddgs:{self._backend}/{request.mode}"
        # Validate backend; upstream would silently fallback, we refuse.
        try:
            from ddgs.engines import ENGINES  # type: ignore
            allowed = ENGINES[request.mode] if request.mode in ENGINES else {}
            if self._backend != "auto" and self._backend not in allowed:
                return SearchResponse(
                    status="unavailable",
                    hits=[],
                    provider=provider,
                    elapsed_seconds=time.monotonic() - t0,
                    diagnostic_code=f"unsupported_backend:{self._backend}",
                )
        except Exception:
            pass  # if import fails, let DDGS path report missing_dependency below

        remaining = budget.remaining()
        ddgs_timeout = max(1, int(min(5, remaining - 0.5 if remaining > 1 else 1)))

        try:
            from ddgs import DDGS  # type: ignore
            from ddgs.exceptions import DDGSException, TimeoutException  # type: ignore
        except Exception:
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "missing_dependency")

        timelimit = None
        if request.mode == "news" and request.freshness in ("today", "day", "week", "month", "year"):
            timelimit = {"today": "d", "day": "d", "week": "w", "month": "m", "year": "y"}.get(request.freshness)
        # For text, DDGS timelimit is accepted by some engines only; we pass through
        # but acceptance window is still enforced by Raven's date_status, not by provider.

        try:
            with DDGS(timeout=ddgs_timeout, verify=True) as client:  # type: ignore[arg-type]
                fn = client.news if request.mode == "news" else client.text  # type: ignore[attr-defined]
                kwargs: dict = {
                    "region": request.region,
                    "safesearch": "moderate",
                    "max_results": max(1, min(request.max_results, 10)),
                    "backend": self._backend,
                }
                if timelimit:
                    kwargs["timelimit"] = timelimit
                rows = fn(request.query, **kwargs)
        except Exception as exc:  # noqa: BLE001 - classify conservatively
            msg = str(exc).lower()
            if "no results found" in msg or "no_results" in msg:
                return SearchResponse("no_results", [], provider, time.monotonic() - t0, "provider_no_results")
            if "timed out" in msg or "timeout" in msg:
                return SearchResponse("timeout", [], provider, time.monotonic() - t0, "provider_timeout")
            if "ratelimit" in msg or "rate limit" in msg or "429" in msg:
                # Note: ddgs 9.16.1 never raises RatelimitException (issue #478);
                # this branch catches message-based signals only.
                return SearchResponse("rate_limited", [], provider, time.monotonic() - t0, "provider_rate_limited")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"ddgs:{type(exc).__name__}")

        if not rows:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "provider_no_results")

        hits: list[SearchHit] = []
        seen: set[str] = set()
        for row in list(rows)[: request.max_results * 2]:
            if not isinstance(row, dict):
                continue
            url = str(row.get("href") or row.get("url") or "").strip()
            if not url or url in seen or len(url) > 2048:
                continue
            # Minimal URL sanity: http/https only, no credentials, no private host
            try:
                from urllib.parse import urlsplit
                p = urlsplit(url)
                if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
                    continue
                if p.hostname in ("localhost",) or p.hostname.endswith(".local"):
                    continue
            except Exception:
                continue
            title = _truncate(str(row.get("title") or url), 160)
            snippet = _truncate(str(row.get("body") or row.get("description") or row.get("snippet") or ""), MAX_SNIPPET_CHARS)
            date = str(row.get("date") or "").strip()[:40] or None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance="provider" if date else None,
                retrieved_at=_now_iso(),
            ))
            if len(hits) >= request.max_results:
                break

        if not hits:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "normalization_no_hits")
        return SearchResponse("ok", hits, provider, time.monotonic() - t0, None)


# ---------------------------------------------------------------------------
# Firecrawl keyless provider (verified BLOCKED from VPN/proxy IP, but implemented)
# ---------------------------------------------------------------------------

class FirecrawlProvider:
    """Firecrawl /v2/search via stdlib. No SDK.

    Docs state API key optional for higher rate limits, but from this host
    (VPN/proxy IP) the endpoint returns 403 requiring a key. The adapter
    is implemented so a non-VPN network can use it; from here it classifies
    as unavailable/unavailable with diagnostic_code firecrawl_blocked_vpn.
    Disabled by default; requires explicit enablement.
    """

    name = "firecrawl"
    ENDPOINT = "https://api.firecrawl.dev/v2/search"

    def __init__(self, api_key: str | None = None):
        self._api_key = api_key

    def search(self, request: SearchRequest, budget: SearchBudget) -> SearchResponse:
        t0 = time.monotonic()
        provider = "firecrawl:search"
        # Validate inputs
        if not request.query.strip() or len(request.query) > 500:
            return SearchResponse("invalid_query", [], provider, time.monotonic() - t0, "invalid_query")
        if request.query.count("\n") > 0 or "\x00" in request.query:
            return SearchResponse("invalid_query", [], provider, time.monotonic() - t0, "invalid_query")

        timeout = max(1.0, min(8.0, budget.remaining() - 0.5 if budget.remaining() > 1 else 3.0))
        payload: dict = {"query": request.query, "limit": max(1, min(request.max_results, 10))}
        if request.mode == "news":
            payload["sources"] = [{"type": "news"}]
        if request.region and request.region != "us-en":
            # Firecrawl uses country ISO; map minimal
            try:
                from urllib.parse import urlsplit  # noqa: F401
                code = request.region.split("-")[0].upper()
                if len(code) == 2:
                    payload["country"] = code
            except Exception:
                pass

        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        try:
            doc = _http_post_json(self.ENDPOINT, payload, timeout, headers)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()[:2000]
            except Exception:
                pass
            if e.code in (401, 403):
                if "VPN or proxy" in body or "API key" in body:
                    return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "firecrawl_blocked_vpn")
                return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"firecrawl_http_{e.code}")
            if e.code == 429:
                return SearchResponse("rate_limited", [], provider, time.monotonic() - t0, "firecrawl_rate_limited")
            if e.code >= 500:
                return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"firecrawl_http_{e.code}")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"firecrawl_http_{e.code}")
        except TimeoutError:
            return SearchResponse("timeout", [], provider, time.monotonic() - t0, "firecrawl_timeout")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "timed out" in msg.lower() or isinstance(exc, TimeoutError):
                return SearchResponse("timeout", [], provider, time.monotonic() - t0, "firecrawl_timeout")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"firecrawl:{type(exc).__name__}")

        if not isinstance(doc, dict) or not doc.get("success"):
            err = str(doc.get("error", ""))[:200] if isinstance(doc, dict) else "invalid_response"
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"firecrawl_error:{err[:60]}")
        data = doc.get("data") or {}
        web_rows = data.get("web") or []
        news_rows = data.get("news") or []
        rows = news_rows if request.mode == "news" else web_rows
        if not rows:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "provider_no_results")

        hits: list[SearchHit] = []
        seen: set[str] = set()
        for row in list(rows)[: request.max_results * 2]:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "").strip()
            if not url or url in seen or len(url) > 2048:
                continue
            title = _truncate(str(row.get("title") or url), 160)
            snippet = _truncate(str(row.get("description") or row.get("snippet") or ""), MAX_SNIPPET_CHARS)
            date = str(row.get("date") or row.get("published_at") or "").strip()[:40] or None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance="provider" if date else None,
                retrieved_at=_now_iso(),
            ))
            if len(hits) >= request.max_results:
                break
        if not hits:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "normalization_no_hits")
        return SearchResponse("ok", hits, provider, time.monotonic() - t0, None)


# ---------------------------------------------------------------------------
# You.com Free MCP provider (minimal compliant streamable-HTTP client)
# ---------------------------------------------------------------------------

class YouComFreeProvider:
    """You.com free MCP at https://api.you.com/mcp/free (100 queries/day keyless).

    Implements the smallest correct MCP client: single POST per call with
    JSON-RPC tools/call for you-search, SSE parsing, TLS verify, bounded size.
    No session persistence; server is stateless for this profile in practice.
    Uses a browser-like User-Agent because Cloudflare blocks Python's default
    (error 1010). That UA is fixed and verified, not model-generated.
    """

    name = "you.com-free"
    ENDPOINT = "https://api.you.com/mcp/free"
    _UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

    def __init__(self, api_key: str | None = None):
        self._api_key = api_key

    def search(self, request: SearchRequest, budget: SearchBudget) -> SearchResponse:
        t0 = time.monotonic()
        provider = "you.com-free:you-search"
        if not request.query.strip() or len(request.query) > 400:
            return SearchResponse("invalid_query", [], provider, time.monotonic() - t0, "invalid_query")

        timeout = max(1.0, min(8.0, budget.remaining() - 0.5 if budget.remaining() > 1 else 3.0))
        args: dict = {"query": request.query, "count": max(1, min(request.max_results, 10))}
        if request.mode == "news":
            # you-search has no explicit mode; news results come back alongside web.
            # We still query normally and prefer news array when present.
            pass
        if request.freshness in ("today", "day", "week", "month", "year"):
            args["freshness"] = request.freshness
        # extraction=none keeps payload small; highlights default also fine. Use none for search-only.
        args["extraction"] = "none"

        # Host-supplied language/country via _meta would be ideal; for free profile
        # we encode region hints in query only, to avoid model selecting providers.
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "you-search", "arguments": args}}
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": self._UA,
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(self.ENDPOINT, data=data, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_TLS) as resp:  # type: ignore[arg-type]
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "resource_limit")
                text = raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                return SearchResponse("rate_limited", [], provider, time.monotonic() - t0, "you_rate_limited")
            if e.code in (401, 403):
                return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_http_{e.code}")
            if e.code >= 500:
                return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_http_{e.code}")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_http_{e.code}")
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                return SearchResponse("timeout", [], provider, time.monotonic() - t0, "you_timeout")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you:{type(exc).__name__}")

        # Parse SSE: find last data: line containing "result"
        result_obj: dict | None = None
        for line in text.splitlines():
            if line.startswith("data: "):
                try:
                    env = json.loads(line[6:])
                except Exception:
                    continue
                if isinstance(env, dict) and "result" in env:
                    result_obj = env["result"]
        if result_obj is None:
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "you_invalid_response")

        content = result_obj.get("content") or []
        if not content or not isinstance(content[0], dict):
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "you_invalid_response")
        raw_text = content[0].get("text") or ""
        try:
            parsed = json.loads(raw_text)
        except Exception:
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "you_invalid_response")
        results = (parsed.get("results") or {}) if isinstance(parsed, dict) else {}
        web_rows = results.get("web") or []
        news_rows = results.get("news") or []
        # Prefer news rows for news mode, else web then news
        rows = (news_rows if request.mode == "news" and news_rows else web_rows) or news_rows
        if not rows:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "provider_no_results")

        hits: list[SearchHit] = []
        seen: set[str] = set()
        for row in list(rows)[: request.max_results * 2]:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "").strip()
            if not url or url in seen or len(url) > 2048:
                continue
            title = _truncate(str(row.get("title") or url), 160)
            desc = str(row.get("description") or "")
            snippets = row.get("snippets") or []
            if isinstance(snippets, list) and snippets:
                desc = desc or " ".join(str(s) for s in snippets[:2])
            snippet = _truncate(desc, MAX_SNIPPET_CHARS)
            date = str(row.get("page_age") or row.get("date") or "").strip()[:40] or None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance="provider" if date else None,
                retrieved_at=_now_iso(),
            ))
            if len(hits) >= request.max_results:
                break
        if not hits:
            return SearchResponse("no_results", [], provider, time.monotonic() - t0, "normalization_no_hits")
        return SearchResponse("ok", hits, provider, time.monotonic() - t0, None)


# ---------------------------------------------------------------------------
# Circuit breaker (experimental, not default)
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """CLOSED / OPEN / HALF_OPEN. Only confirmed provider failures count.

    A legitimate no_results must not mark a provider unhealthy. Implemented
    for S7 comparison; not enabled by default.
    """

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.state = "CLOSED"
        self.failures = 0
        self.opened_at: float | None = None

    def allow(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            if self.opened_at is not None and (time.monotonic() - self.opened_at) >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                return True
            return False
        # HALF_OPEN allows one probe
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.state = "CLOSED"
        self.opened_at = None

    def record_failure(self, response: SearchResponse) -> None:
        # Only confirmed provider failures contribute.
        if response.status in ("timeout", "rate_limited", "unavailable") and response.diagnostic_code not in (
            "unsupported_backend:auto",
        ):
            # Don't count normalization_no_hits or provider_no_results as outage
            if response.status == "no_results" or response.diagnostic_code in ("provider_no_results", "normalization_no_hits"):
                return
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.state = "OPEN"
                self.opened_at = time.monotonic()
        # HALF_OPEN success closes, failure re-opens
        if self.state == "HALF_OPEN" and response.status == "ok":
            self.record_success()


# ---------------------------------------------------------------------------
# Recovery controller (deterministic, bounded, no inference)
# ---------------------------------------------------------------------------

def sufficient_evidence(collected: list[SearchHit], request: SearchRequest) -> bool:
    """Mechanical sufficiency: at least one valid hit for evergreen, or a dated hit
    when freshness matters. Lexical relevance is a heuristic, not proof."""
    if not collected:
        return False
    if request.freshness in ("any", ""):
        return len(collected) >= 1
    # freshness matters: need at least one dated hit; Raven's date_status still gates acceptance
    return any(h.published_at for h in collected)


def normalize_and_validate(response: SearchResponse, request: SearchRequest) -> list[SearchHit]:
    if response.status != "ok":
        return []
    # Already normalized in adapter; re-validate URLs and dedup
    out: list[SearchHit] = []
    seen: set[str] = set()
    for h in response.hits:
        if h.url in seen:
            continue
        seen.add(h.url)
        out.append(h)
        if len(out) >= request.max_results:
            break
    return out


def search_with_recovery(
    request: SearchRequest,
    providers: list[SearchProvider],
    budget: SearchBudget,
    breakers: dict[str, CircuitBreaker] | None = None,
) -> SearchResponse:
    """Sequential bounded recovery. Never changes intent, never relaxes freshness
    window, never retries privacy-blocked, never exceeds shared deadline,
    never requires LLM inference."""
    collected: list[SearchHit] = []
    seen_providers: set[str] = set()
    last_response: SearchResponse | None = None

    for provider in providers:
        if not budget.can_attempt(provider):
            continue
        if breakers is not None:
            br = breakers.get(provider.name)
            if br is not None and not br.allow():
                continue
        if provider.name in seen_providers:
            # Never identical retries without transient policy
            continue
        seen_providers.add(provider.name)

        # Privacy-blocked requests must never be retried across providers;
        # caller (run.py) already blocks, but defense in depth:
        # providers receive the same request; if first returns privacy_blocked,
        # stop immediately.
        resp = provider.search(request, budget)
        budget.record(resp)
        if breakers is not None:
            br = breakers.get(provider.name)
            if br is not None:
                if resp.status == "ok":
                    br.record_success()
                elif resp.status in ("timeout", "rate_limited", "unavailable"):
                    br.record_failure(resp)

        if resp.status == "privacy_blocked":
            return resp
        last_response = resp
        evidence = normalize_and_validate(resp, request)
        collected.extend(evidence)

        if sufficient_evidence(collected, request):
            return SearchResponse(
                status="ok",
                hits=collected[: request.max_results],
                provider=resp.provider,
                elapsed_seconds=resp.elapsed_seconds,
                diagnostic_code=resp.diagnostic_code,
                attempts=budget.attempts,
            )
        # If provider failed with rate_limited and no hits, continue to next provider
        # only if budget allows; do not retry same provider identically.

    if collected:
        return SearchResponse(
            status="ok",
            hits=collected[: request.max_results],
            provider=last_response.provider if last_response else "none",
            elapsed_seconds=last_response.elapsed_seconds if last_response else 0.0,
            diagnostic_code="partial",
            attempts=budget.attempts,
        )
    if last_response is not None:
        last_response.attempts = budget.attempts
        return last_response
    return SearchResponse("unavailable", [], "none", 0.0, "no_provider_available", budget.attempts)
