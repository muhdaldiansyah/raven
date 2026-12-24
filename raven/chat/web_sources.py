"""One public lookup. Run the HTTPS client in an isolated, killable Python process."""
import http.client
import json
import re
import socket
import sys
from urllib.parse import quote, urlsplit

_SEARCH = "mcp.parallel.ai"
_PYPI = "pypi.org"
_GITHUB = "api.github.com"
_MAX_BYTES = 2 * 1024 * 1024
_IGNORE = frozenset("what is the when are how according to did which who and of in on at for a does do by "
                    "was it its an that dan apa yang berapa siapa di mana".split())


def destination(query):
    """Return the exact host, path and optional search terms for approval and dispatch."""
    if not query or not query.isprintable() or len(query) > 400 or len(query.split()) > 50:
        raise ValueError("Use one public question of up to 400 characters and 50 words.")
    prefix, separator, name = query.partition(":")
    if separator and prefix.lower() == "pypi":
        if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]{0,126}[a-zA-Z0-9])?", name):
            raise ValueError("Use /web pypi:PACKAGE for the latest PyPI version.")
        return _PYPI, f"/pypi/{name}/json", ""
    if separator and prefix.lower() == "github":
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/(?!\.{1,2}$)[a-zA-Z0-9._-]{1,100}", name):
            raise ValueError("Use /web github:OWNER/REPO for the latest full GitHub release.")
        return _GITHUB, f"/repos/{name}/releases/latest", ""
    words = re.findall(r"[\w.-]+", query)
    if not words:
        raise ValueError("Include search terms in the question.")
    return _SEARCH, "/mcp", " ".join([w for w in words if w.lower() not in _IGNORE] or words)


def valid_terms(text):
    return bool(re.fullmatch(r"[\w .:+#/-]{1,180}", text) and any(c.isalnum() for c in text)
                and len(text.split()) <= 24 and "://" not in text)


def _get(query):
    planned = isinstance(query, list)
    if planned:
        query, selected = query
    host, path, terms = destination(query)
    if planned:
        if not terms or (selected != terms and not valid_terms(selected)):
            raise ValueError
        terms = selected
    headers = {"User-Agent": "Raven/1.0 (+https://github.com/muhdaldiansyah/raven)",
               "Accept": "application/json"}
    body = None
    if terms:
        args = {"objective": query + " Prefer primary sources and official records with dates.",
                "search_queries": [terms]}
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "web_search", "arguments": args}})
        headers.update({"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    conn = http.client.HTTPSConnection(host, timeout=8)
    try:
        conn.request("POST" if body else "GET", path, body, headers)
        with conn.getresponse() as response:
            if response.status != 200:
                return {"error": f"{host} returned HTTP {response.status}."}
            raw = response.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise ValueError
            return _decode(host, path, raw)
    finally:
        conn.close()


def _decode(host, path, raw):
    if host == _SEARCH:
        # Stateless MCP replies may be a single SSE message or plain JSON.
        if raw.startswith((b"event:", b"data:")):
            raw = b"\n".join(line[5:] for line in raw.splitlines() if line.startswith(b"data:"))
        doc = json.loads(raw)
        if doc.get("jsonrpc") != "2.0" or doc.get("id") != 1 or "error" in doc or doc["result"].get("isError"):
            return {"error": "Search unavailable or rate limited. No answer retrieved."}
        return _excerpts(doc["result"]["structuredContent"]["results"])

    doc = json.loads(raw)
    if host == _PYPI:
        name = path.split("/")[2]
        version = doc["info"]["version"]
        if re.sub("[-_.]+", "-", name.lower()) != re.sub("[-_.]+", "-", doc["info"]["name"].lower()):
            raise ValueError
        base = f"https://pypi.org/project/{name}/"
    else:
        name = "/".join(path.split("/")[2:4])
        version = doc["tag_name"]
        if doc["draft"] is not False or doc["prerelease"] is not False:
            raise ValueError
        base = f"https://github.com/{name}/releases/tag/"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,99}", version):
        raise ValueError
    url = base + quote(version, safe="+") + ("/" if host == _PYPI else "")
    if host == _GITHUB and doc["html_url"].lower() != url.lower():
        raise ValueError
    return {"version": version, "url": url}


def _excerpts(rows):
    if not isinstance(rows, list):
        raise ValueError
    sources = []
    for row in rows[:5]:
        url = row["url"]
        # Links are for display only. Neither Raven nor the model can visit a result.
        if len(url) > 512 or not url.isascii() or not url.isprintable():
            continue
        if not re.fullmatch(r"https://(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}(?:/[^\s\\<>\x60]*)?", url):
            continue
        if urlsplit(url).hostname.endswith((".local", ".localhost", ".internal")):
            continue
        parts = row["excerpts"]
        if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
            raise ValueError
        text = " ".join(" ".join(parts).split())
        text = re.sub(r"\[([^\]]{0,160})\]\([^) ]{1,500}\)", r"\1", text)
        limit = 1400 if sources else 2600
        if len(text) > limit and not text[limit].isspace() and not text[limit - 1].isspace():
            # A cut inside a word or decimal must never create a new exact match.
            limit = text.rfind(" ", 0, limit) + 1
        text = text[:limit]
        if text and text.isprintable():
            sources.append((url, text))
        if len(sources) == 2:
            break
    return {"sources": sources}


if __name__ == "__main__":
    try:
        result = _get(json.loads(sys.stdin.buffer.read(8192)))
    except socket.gaierror:
        result = {"error": "Cannot resolve the web service. Check DNS and network access."}
    except (OSError, http.client.HTTPException, ValueError, TypeError, LookupError, AttributeError, RecursionError):
        result = {"error": "Web lookup failed or returned an invalid response."}
    print(json.dumps(result))
