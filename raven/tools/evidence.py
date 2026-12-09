"""Normalize untrusted search evidence and render verified source references."""
from dataclasses import dataclass
import ipaddress
import json
import re
from unicodedata import category
import urllib.parse

from .config import (
    _SEARCH_MAX_URL_CHARS, _SEARCH_MAX_DOMAIN_CHARS, _SEARCH_MAX_TITLE_CHARS,
    _SEARCH_MAX_SNIPPET_CHARS, _SEARCH_MAX_RESULTS, _SEARCH_MAX_EVIDENCE_BYTES,
)


@dataclass(frozen=True)
class SearchEvidence:
    status: str
    results: tuple[dict[str, object], ...]
    source_map: dict[int, str]
    message: str | None = None
    op: str = "search"  # search | fetch | find

    def to_tool_json(self) -> str:
        payload: dict[str, object] = {"status": self.status, "results": list(self.results)}
        if self.message:
            payload["message"] = self.message
        return json.dumps(payload, ensure_ascii=False, allow_nan=False)


_SPECIAL_TAG_RE = re.compile(
    r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]"
)

_SEARCH_STATUS_MESSAGES: dict[str, str] = {
    "no_results": (
        "Web search returned no results. This does NOT mean the information does not exist or has not happened. "
        "Do not call tools again, do not guess, do not answer from memory, and do not invent references; "
        "state clearly that web search returned no results so you cannot verify the answer."
    ),
    "timeout": (
        "Web search timed out before results were returned. "
        "Do not call tools again, do not guess, do not answer from memory, and do not invent references; "
        "state clearly that web search timed out."
    ),
    "rate_limited": (
        "Web search was rate limited by external search providers. "
        "Do not call tools again, do not guess, do not answer from memory, and do not invent references; "
        "state clearly that web search was rate limited."
    ),
    "provider_error": (
        "The web search providers returned an error. "
        "Do not call tools again, do not guess, do not answer from memory, and do not invent references; "
        "state clearly that web search failed."
    ),
    "unavailable": (
        "Web search is currently unavailable. "
        "Do not call tools again, do not guess, do not answer from memory, and do not invent references; "
        "state clearly that web search is unavailable."
    ),
    "invalid_query": (
        "Web search was skipped because the search query was empty or exceeded the 300-character limit. "
        "Do not call tools again and do not guess; state the limitation clearly."
    ),
    "history_query_blocked": (
        "Search was not sent: its keywords are not a contiguous part of the current user message. "
        "Ask the user to restate the explicit public search keywords in their next message. Do not guess or search again."
    ),
    "privacy_blocked": (
        "Web search was blocked because the query appeared to contain private or sensitive information. "
        "Do not call tools again; explain clearly that sensitive information cannot be sent to web search."
    ),
}

_SEARCH_USER_STATUS: dict[str, str] = {
    "no_results": "No web search results found.",
    "timeout": "Web search timed out.",
    "rate_limited": "Web search rate limited.",
    "provider_error": "Web search providers returned an error.",
    "unavailable": "Web search unavailable.",
    "invalid_query": "Web search skipped (invalid query).",
    "privacy_blocked": "Web search blocked (sensitive query).",
    "history_query_blocked": "Web search not sent: restate the public search keywords.",
}


_READ_USER_STATUS: dict[str, str] = {
    "authorization_denied": "Not an authorized source.",
    "unknown_source": "Page not read in this turn.",
    "unsafe_destination": "Blocked an unsafe address.",
    "invalid_url": "Blocked an invalid address.",
    "redirect_denied": "Blocked a redirect to another site.",
    "redirect_loop": "Redirect loop.",
    "redirect_limit": "Too many redirects.",
    "invalid_redirect": "Invalid redirect.",
    "blocked": "The site refused the request.",
    "http_error": "The page returned an error.",
    "timeout": "The page timed out.",
    "tls_error": "Certificate could not be verified.",
    "transport_error": "Connection failed.",
    "unsupported_content": "Unsupported content type.",
    "unsupported_encoding": "Unsupported content encoding.",
    "invalid_framing": "Malformed response.",
    "empty_content": "No readable text.",
    "parse_error": "The page could not be parsed.",
    "resource_limit": "The page exceeded size limits.",
    "missing_dependency": "Page reading needs install.py.",
    "budget_exhausted": "Page request limit reached.",
    "repeated_call": "Repeated request skipped.",
    "worker_error": "Page reader failed.",
}


def _error_evidence(status: str, message: str | None = None) -> SearchEvidence:
    code = status if status in _SEARCH_STATUS_MESSAGES else "unavailable"
    return SearchEvidence(code, (), {}, message or _SEARCH_STATUS_MESSAGES[code])


def _validate_source_url(raw_url: object) -> tuple[str, str, tuple[str, str, int | None, str, str]] | None:
    if not isinstance(raw_url, str):
        return None
    url = raw_url.strip()
    if not url or len(url) > _SEARCH_MAX_URL_CHARS:
        return None
    if any(ch.isspace() or category(ch).startswith("C") for ch in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return None
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            return None
    else:
        if not addr.is_global:
            return None
    norm_port = None if (scheme == "http" and port == 80) or (scheme == "https" and port == 443) else port
    canon = (scheme, host, norm_port, parts.path.rstrip("/") or "/", parts.query)
    domain = host.removeprefix("www.")[:_SEARCH_MAX_DOMAIN_CHARS]
    return url, domain, canon


def _neutralize_untrusted_text(value: object, max_chars: int) -> str:
    text = "" if value is None else str(value)
    cleaned = "".join(" " if category(ch).startswith("C") else ch for ch in text)
    cleaned = " ".join(cleaned.split())
    cleaned = cleaned.replace("<|", "< |").replace("|>", "| >")
    cleaned = _SPECIAL_TAG_RE.sub(
        lambda m: f"< {m.group(1)}" if m.group(1) is not None else f"[ {m.group(2)}]",
        cleaned,
    )
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max(0, max_chars - 3)].rstrip() + "..."
    return cleaned


def _normalize_search_results(raw_rows: object) -> SearchEvidence:
    if not isinstance(raw_rows, list):
        return _error_evidence("unavailable")
    seen_urls: set[tuple[str, str, int | None, str, str]] = set()
    seen_content: set[tuple[str, str]] = set()
    entries: list[tuple[dict[str, object], str]] = []

    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        validated = _validate_source_url(row.get("href") or row.get("url"))
        if validated is None:
            continue
        url, domain, canon = validated
        if canon in seen_urls:
            continue
        title = _neutralize_untrusted_text(row.get("title") or domain, _SEARCH_MAX_TITLE_CHARS) or domain
        snippet = _neutralize_untrusted_text(row.get("body") or row.get("snippet") or "", _SEARCH_MAX_SNIPPET_CHARS)
        dedup_key = (title.casefold(), snippet.casefold())
        if dedup_key in seen_content:
            continue
        seen_urls.add(canon)
        seen_content.add(dedup_key)
        item: dict[str, object] = {"id": len(entries) + 1, "title": title, "domain": domain, "snippet": snippet}
        date = row.get("date")
        if isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            item["date"] = date  # publication day from the news endpoint
        publisher = _neutralize_untrusted_text(row.get("publisher") or "", _SEARCH_MAX_DOMAIN_CHARS)
        if publisher:
            item["publisher"] = publisher
        entries.append((item, url))
        if len(entries) >= _SEARCH_MAX_RESULTS:
            break

    if not entries:
        return _error_evidence("no_results")

    # Enforce strict aggregate evidence byte budget (<= 2,048 tokens).
    while entries:
        results_list = [item for item, _ in entries]
        encoded = json.dumps({"status": "ok", "results": results_list}, ensure_ascii=False).encode("utf-8")
        if len(encoded) <= _SEARCH_MAX_EVIDENCE_BYTES:
            source_map = {int(item["id"]): url for item, url in entries}
            return SearchEvidence("ok", tuple(results_list), source_map)
        if len(entries) > 1:
            entries.pop()
            continue
        item, url = entries[0]
        snip = str(item["snippet"])
        if len(snip) <= 64:
            return _error_evidence("no_results")
        item["snippet"] = snip[: len(snip) // 2].rstrip() + "..."
    return _error_evidence("no_results")


def _search_summary_line(evidence: SearchEvidence) -> str:
    if evidence.op != "search":
        if evidence.status == "ok":
            return "Page read." if evidence.op == "fetch" else "Passages found."
        return _READ_USER_STATUS.get(evidence.status, "Page unavailable.")
    if evidence.status == "ok":
        count = len(evidence.source_map)
        return f"{count} {'source' if count == 1 else 'sources'} retrieved."
    return _SEARCH_USER_STATUS.get(evidence.status, "Web search unavailable.")


def _select_sources(source_map: dict[int, str], cited_ids: list[int]) -> tuple[tuple[int, str], ...]:
    if not source_map:
        return ()
    valid = sorted({sid for sid in cited_ids if sid in source_map})
    ids = valid if valid else sorted(source_map)
    return tuple((sid, source_map[sid]) for sid in ids)


def _format_sources(sources: tuple[tuple[int, str], ...]) -> str:
    if not sources:
        return ""
    return "\n".join(["Sources:", *(f"[{sid}] {url}" for sid, url in sources)])
