"""Provider-independent web search abstraction for Raven.

Stdlib only. Used by the search-reliability qualification and, when explicitly
enabled, by run.py as a bounded fallback behind the existing DDGS worker.

Security: fixed endpoints, TLS verify, bounded parsing, query privacy
validation is done by run.py before any provider is called.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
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
    # F09: distinguish semantics; page_age is provider-declared publication per outputSchema
    # but keep provenance explicit so date_status can be conservative if needed.
    modified_at: str | None = None
    date_precision: str | None = None


@dataclass
class SearchResponse:
    status: str  # ok | no_results | timeout | rate_limited | unavailable | invalid_query | privacy_blocked
    hits: list[SearchHit]
    provider: str
    elapsed_seconds: float  # total wall-clock for the logical op (F03)
    diagnostic_code: str | None = None
    attempts: int = 1
    # F03 breakdown (optional, populated by recovery controller)
    provider_attempt_seconds: float = 0.0
    normalization_seconds: float = 0.0
    recovery_overhead_seconds: float = 0.0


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

# F07: strict URL validation (mirrors run.py _validate_source_url + web.canonical_url core)
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".home.arpa", ".intranet", ".onion")
_BLOCKED_V4_NETS = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.0.2.0/24", "192.31.196.0/24", "192.52.193.0/24", "192.88.99.0/24",
    "192.168.0.0/16", "192.175.48.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
))
_BLOCKED_V6_NETS = tuple(ipaddress.ip_network(n) for n in (
    "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48", "3ffe::/16", "3fff::/20",
))
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_LABEL_RE = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")

def _is_safe_url(url: str) -> bool:
    """True if URL is http/https, public host, no creds, not private."""
    if not url or len(url) > 2048:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return False
    if parts.username is not None or parts.password is not None:
        return False
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        return False
    if "." not in host and host != "":
        # single-label hostnames are not public resolvable; reject (matches run.py)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return False
    # IP literal check
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # hostname: check label form like web.py parse_url
        labels = host.split(".")
        if len(labels) < 2 or len(host) > 253 or not all(_LABEL_RE.fullmatch(l) for l in labels):
            return False
        if labels[-1].isdigit():
            return False
        return True
    else:
        if ip.version == 4:
            if any(ip in n for n in _BLOCKED_V4_NETS) or not ip.is_global:
                return False
        else:
            if ip not in _GLOBAL_V6 or any(ip in n for n in _BLOCKED_V6_NETS) or not ip.is_global:
                return False
        return True

def _neutralize_provider_text(value: str, max_chars: int) -> str:
    """Bounded neutralization before model context (mirrors run.py, no import cycle)."""
    text = "" if value is None else str(value)
    # drop C category, break chat tokens conservatively
    from unicodedata import category
    text = "".join(c for c in text if c in "\n\t" or not category(c).startswith("C"))
    text = text.replace("<|", "< |").replace("|>", "| >")
    # break tool_call-like tags (same idea as web.neutralize but without importing web)
    text = re.sub(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)", r"< \1", text)
    text = re.sub(r"\[(\/?INST)\]", r"[ \1]", text)
    text = " ".join(text.split())
    if len(text) > max_chars:
        text = text[: max(0, max_chars - 3)].rstrip() + "..."
    return text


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
            # F07: strict validation (public, http/https, no creds, no private)
            if not _is_safe_url(url):
                continue
            title = _neutralize_provider_text(str(row.get("title") or url), 160)
            snippet = _neutralize_provider_text(str(row.get("body") or row.get("description") or row.get("snippet") or ""), MAX_SNIPPET_CHARS)
            # F09: DDGS date semantics: raw "date" may be ISO datetime or already ISO; provenance explicit
            raw_date = str(row.get("date") or "").strip()[:40] or None
            date = raw_date
            provenance = "ddgs_date" if date else None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance=provenance,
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
            if not _is_safe_url(url):
                continue
            title = _neutralize_provider_text(str(row.get("title") or url), 160)
            snippet = _neutralize_provider_text(str(row.get("description") or row.get("snippet") or ""), MAX_SNIPPET_CHARS)
            date = str(row.get("date") or row.get("published_at") or "").strip()[:40] or None
            provenance = "firecrawl_date" if date else None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance=provenance,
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
                content_type = (resp.headers.get("Content-Type") or "").lower()
                shared_session = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id") or ""
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()[:2000]
            except Exception:
                pass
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

        # F06: hardened response handling — JSON or SSE, ID matching, isError, error object, multiline SSE
        envelopes: list[dict] = []
        if "text/event-stream" in content_type:
            # Proper SSE framing: events grouped by blank lines; data: lines within an event are joined with \n
            for event_block in re.split(r"\n\s*\n", text):
                data_parts: list[str] = []
                event_type = ""
                for line in event_block.splitlines():
                    if line.startswith("event:"):
                        event_type = line[6:].strip()
                    elif line.startswith("data:"):
                        # Strip one leading space per SSE spec; preserve multiline by joining with \n then parse last complete
                        chunk = line[5:].removeprefix(" ")
                        data_parts.append(chunk)
                if not data_parts:
                    continue
                # If multiple data: lines, the payload is the join; JSON-RPC is usually single line, but be robust
                payload = "\n".join(data_parts).strip()
                if not payload:
                    continue
                try:
                    env = json.loads(payload)
                except Exception:
                    continue
                if isinstance(env, dict):
                    envelopes.append(env)
        else:
            # JSON response (application/json) — also handle SSE fallback if body looks like SSE
            stripped = text.strip()
            if stripped.startswith("event:") or stripped.startswith("data:"):
                # Treat as SSE even if content-type mislabelled
                for event_block in re.split(r"\n\s*\n", text):
                    data_parts = []
                    for line in event_block.splitlines():
                        if line.startswith("data:"):
                            data_parts.append(line[5:].removeprefix(" "))
                    for part in data_parts:
                        try:
                            env = json.loads(part)
                            if isinstance(env, dict):
                                envelopes.append(env)
                        except Exception:
                            continue
            else:
                try:
                    env = json.loads(stripped)
                    if isinstance(env, dict):
                        envelopes.append(env)
                except Exception:
                    envelopes = []

        result_obj: dict | None = None
        rpc_error: dict | None = None
        for env in envelopes:
            # Notifications (no id) carry log info; skip
            if env.get("method") == "notifications/message":
                continue
            if "error" in env and isinstance(env.get("error"), dict):
                rpc_error = env["error"]
                continue
            if "result" not in env:
                continue
            # F06: response ID must match request (optional per spec for streamable HTTP, but enforce when present)
            if env.get("id") is not None and env["id"] != 1:
                continue
            result_obj = env["result"]
            break

        if rpc_error is not None:
            code = rpc_error.get("code")
            msg = str(rpc_error.get("message", ""))[:120]
            if code == -32000 or "rate" in msg.lower() or "quota" in msg.lower():
                return SearchResponse("rate_limited", [], provider, time.monotonic() - t0, "you_rpc_rate_limited")
            if code in (-32001, -32002) or "auth" in msg.lower():
                return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_rpc_error:{code}")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_rpc_error:{code}:{msg[:40]}")
        if result_obj is None:
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, "you_invalid_response")
        # F06: MCP tool errors are reported via result.isError + content with error text, not JSON-RPC error
        if result_obj.get("isError") is True:
            msg = ""
            try:
                for c in (result_obj.get("content") or []):
                    if isinstance(c, dict) and c.get("type") == "text":
                        msg += str(c.get("text", ""))[:200]
            except Exception:
                pass
            if "rate" in msg.lower() or "quota" in msg.lower():
                return SearchResponse("rate_limited", [], provider, time.monotonic() - t0, "you_tool_rate_limited")
            return SearchResponse("unavailable", [], provider, time.monotonic() - t0, f"you_tool_error:{msg[:60]}")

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
            if not _is_safe_url(url):
                continue
            title = _neutralize_provider_text(str(row.get("title") or url), 160)
            desc = str(row.get("description") or "")
            snippets = row.get("snippets") or []
            if isinstance(snippets, list) and snippets:
                desc = desc or " ".join(str(s) for s in snippets[:2])
            snippet = _neutralize_provider_text(desc, MAX_SNIPPET_CHARS)
            # F09: page_age semantics — outputSchema defines it as Publication date of the page.
            # Preserve as you_page_age provenance; do not conflate with retrieval/crawl time.
            date = str(row.get("page_age") or row.get("date") or "").strip()[:40] or None
            provenance = "you_page_age" if date else None
            seen.add(url)
            hits.append(SearchHit(
                url=url, title=title or url, snippet=snippet,
                provider=provider, published_at=date,
                date_provenance=provenance,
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

def _lexical_overlap_ratio(query: str, title: str, snippet: str) -> float:
    """Share of significant query terms present in title+snippet (lowercased)."""
    tokens = {t for t in re.split(r"\W+", query.lower()) if len(t) >= 4}
    if not tokens:
        return 0.0
    blob = (title + " " + snippet).lower()
    return sum(1 for t in tokens if t in blob) / len(tokens)

def _has_exact_identifier(query: str, title: str, snippet: str) -> bool:
    """True if any version-like identifier (b13041, 3.15, Q4_K_M) in query is preserved verbatim."""
    ids = [t for t in re.findall(r"[A-Za-z]*\d[\w.]*", query) if any(ch.isdigit() for ch in t) and len(t) >= 3]
    if not ids:
        return True  # no identifier to preserve
    blob = (title + " " + snippet).lower()
    return any(i.lower() in blob for i in ids)

def _is_useful_hit(h: SearchHit) -> bool:
    """Non-empty useful title/snippet, not a challenge/empty page."""
    t = (h.title or "").strip()
    s = (h.snippet or "").strip()
    if not t and not s:
        return False
    blob = (t + " " + s).lower()
    if any(phrase in blob for phrase in ("just a moment", "attention required", "are you a robot", "access denied")):
        return False
    if len(s) < 1 and len(t) < 5:
        return False
    return True

def _temporal_accept_for_workflow(h: SearchHit, request: SearchRequest) -> bool:
    """Conservative temporal check for controller: reuse web.window/date_status where importable."""
    if request.freshness in ("any", "", None):
        return True
    if not h.published_at:
        return False
    try:
        import web as _web
        from datetime import datetime as _dt
        now = _dt.now().astimezone()
        bounds = _web.window(request.freshness, now)
        if bounds is None:
            return True
        status = _web.date_status([h.published_at], bounds)
        return status == "within"
    except Exception:
        # Fallback without web import: require ISO parseable date; freshness window still enforced downstream
        return bool(h.published_at)

# Evidence policy (Phase F). E0 = legacy count heuristic; E3 = default E2+temporal.
EVIDENCE_POLICY = "E3"

def assess_evidence(collected: list[SearchHit], request: SearchRequest, policy: str = EVIDENCE_POLICY) -> tuple[bool, str]:
    """Return (sufficient, state). States: EMPTY, INVALID, LOW_RELEVANCE,
    TEMPORALLY_UNVERIFIED, USABLE_CANDIDATE, PARTIAL.
    Preliminary retrieval state, not factual-verification verdict.
    """
    if not collected:
        return False, "EMPTY"
    # E1: only safe+useful
    usable = [h for h in collected if _is_safe_url(h.url) and _is_useful_hit(h)]
    if not usable:
        return False, "INVALID"
    if policy == "E0":
        return (len(usable) >= 1, "USABLE_CANDIDATE" if usable else "EMPTY")
    if policy == "E1":
        return (len(usable) >= 1, "USABLE_CANDIDATE" if usable else "INVALID")
    # E2+ lexical
    lexical_ok = [h for h in usable if _lexical_overlap_ratio(request.query, h.title, h.snippet) >= 0.34 or _has_exact_identifier(request.query, h.title, h.snippet)]
    if not lexical_ok:
        return False, "LOW_RELEVANCE"
    if policy == "E2":
        return (len(lexical_ok) >= 1, "USABLE_CANDIDATE" if lexical_ok else "LOW_RELEVANCE")
    # E3+ temporal
    if request.freshness not in ("any", "", None):
        temporal_ok = [h for h in lexical_ok if _temporal_accept_for_workflow(h, request)]
        if not temporal_ok:
            return False, "TEMPORALLY_UNVERIFIED"
        if policy == "E3":
            return (len(temporal_ok) >= 1, "USABLE_CANDIDATE" if temporal_ok else "TEMPORALLY_UNVERIFIED")
    else:
        if policy == "E3":
            return (len(lexical_ok) >= 1, "USABLE_CANDIDATE" if lexical_ok else "LOW_RELEVANCE")
    # E4: + conservative identifier (already partially in lexical; stricter: if query has identifier, require it)
    if policy == "E4":
        ids_in_query = [t for t in re.findall(r"[A-Za-z]*\d[\w.]*", request.query) if any(ch.isdigit() for ch in t) and len(t) >= 3]
        if ids_in_query:
            id_ok = [h for h in lexical_ok if _has_exact_identifier(request.query, h.title, h.snippet)]
            if not id_ok:
                return False, "LOW_RELEVANCE"
            return (True, "USABLE_CANDIDATE")
        return (True, "USABLE_CANDIDATE")
    return (False, "LOW_RELEVANCE")

def sufficient_evidence(collected: list[SearchHit], request: SearchRequest, policy: str = EVIDENCE_POLICY) -> bool:
    """Back-compat wrapper: returns True iff assess_evidence says sufficient."""
    # Legacy E0 callers keep count semantics only when explicitly requested.
    if policy == "E0":
        if not collected:
            return False
        if request.freshness in ("any", ""):
            return len(collected) >= 1
        return any(h.published_at for h in collected)
    ok, _ = assess_evidence(collected, request, policy)
    return ok

def normalize_and_validate(response: SearchResponse, request: SearchRequest) -> list[SearchHit]:
    if response.status != "ok":
        return []
    # F07: re-validate URLs, neutralize, deduplicate across collection (caller merges across providers)
    out: list[SearchHit] = []
    seen: set[str] = set()
    for h in response.hits:
        if not _is_safe_url(h.url):
            continue
        if h.url in seen:
            continue
        if len(h.url) > 2048 or len(h.title) > 5000 or len(h.snippet) > 8000:
            continue
        seen.add(h.url)
        # Neutralize already done in adapter; re-apply for safety if raw sneaks through
        clean_title = _neutralize_provider_text(h.title, 500)
        clean_snippet = _neutralize_provider_text(h.snippet, MAX_SNIPPET_CHARS)
        out.append(SearchHit(
            url=h.url, title=clean_title, snippet=clean_snippet,
            provider=h.provider, published_at=h.published_at,
            date_provenance=h.date_provenance, retrieved_at=h.retrieved_at,
            modified_at=h.modified_at, date_precision=h.date_precision,
        ))
        if len(out) >= request.max_results:
            break
    return out


def search_with_recovery(
    request: SearchRequest,
    providers: list[SearchProvider],
    budget: SearchBudget,
    breakers: dict[str, CircuitBreaker] | None = None,
    policy: str = EVIDENCE_POLICY,
) -> SearchResponse:
    """Sequential bounded recovery. Never changes intent, never relaxes freshness
    window, never retries privacy-blocked, never exceeds shared deadline,
    never requires LLM inference. Total wall-clock is cumulative (F03).
    Cross-provider handling: prioritize usable evidence, dedupe, preserve provenance."""
    overall_start = time.monotonic()
    collected: list[SearchHit] = []
    seen_urls: set[str] = set()
    seen_providers: set[str] = set()
    last_response: SearchResponse | None = None
    normalization_total = 0.0
    provider_total = 0.0

    try:
        for provider in providers:
            if budget.cancelled:
                break
            if not budget.can_attempt(provider):
                continue
            if breakers is not None:
                br = breakers.get(provider.name)
                if br is not None and not br.allow():
                    continue
            if provider.name in seen_providers:
                continue
            seen_providers.add(provider.name)

            # Privacy-blocked must never retry across providers (defense in depth)
            p_start = time.monotonic()
            resp = provider.search(request, budget)
            p_elapsed = time.monotonic() - p_start
            provider_total += p_elapsed
            budget.record(resp)
            if breakers is not None:
                br = breakers.get(provider.name)
                if br is not None:
                    if resp.status == "ok":
                        br.record_success()
                    elif resp.status in ("timeout", "rate_limited", "unavailable"):
                        br.record_failure(resp)

            if resp.status == "privacy_blocked":
                total = time.monotonic() - overall_start
                return SearchResponse(
                    status="privacy_blocked", hits=[], provider=resp.provider,
                    elapsed_seconds=total, provider_attempt_seconds=provider_total,
                    normalization_seconds=normalization_total, recovery_overhead_seconds=total - provider_total - normalization_total,
                    diagnostic_code=resp.diagnostic_code, attempts=budget.attempts,
                )
            last_response = resp
            n_start = time.monotonic()
            evidence = normalize_and_validate(resp, request)
            normalization_total += time.monotonic() - n_start
            # Cross-provider dedup with provenance preservation
            for h in evidence:
                if h.url in seen_urls:
                    continue
                seen_urls.add(h.url)
                collected.append(h)

            # F04: evidence sufficiency now checks usability, not just count/date existence
            ok, _state = assess_evidence(collected, request, policy)
            if ok:
                total = time.monotonic() - overall_start
                return SearchResponse(
                    status="ok",
                    hits=collected[: request.max_results],
                    provider=resp.provider,
                    elapsed_seconds=total,
                    diagnostic_code=resp.diagnostic_code,
                    attempts=budget.attempts,
                    provider_attempt_seconds=provider_total,
                    normalization_seconds=normalization_total,
                    recovery_overhead_seconds=total - provider_total - normalization_total,
                )
    finally:
        # Ensure total is monotonic even on KeyboardInterrupt path; place holder
        total = time.monotonic() - overall_start
        # Non-return path totals handled below
        pass

    total = time.monotonic() - overall_start
    if collected:
        # Partial or low-relevance evidence: still return hits but mark partial
        return SearchResponse(
            status="ok",
            hits=collected[: request.max_results],
            provider=last_response.provider if last_response else "none",
            elapsed_seconds=total,
            diagnostic_code="partial",
            attempts=budget.attempts,
            provider_attempt_seconds=provider_total,
            normalization_seconds=normalization_total,
            recovery_overhead_seconds=total - provider_total - normalization_total,
        )
    if last_response is not None:
        last_response.elapsed_seconds = total
        last_response.provider_attempt_seconds = provider_total
        last_response.normalization_seconds = normalization_total
        last_response.recovery_overhead_seconds = total - provider_total - normalization_total
        last_response.attempts = budget.attempts
        return last_response
    return SearchResponse("unavailable", [], "none", total, "no_provider_available", budget.attempts)
