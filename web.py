"""Public-web reading for Raven: URL policy, pinned transport, bounded extraction,
passage search and the turn-scoped source store.

Fetching and parsing run in an isolated worker process (`python -I -B web.py`).
Standard library only, plus the lxml that is installed alongside ddgs.
"""

from __future__ import annotations

import codecs
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, time as day_time, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from http import client as http_client
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import sys
import time
from unicodedata import category, normalize
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

MAX_URL_CHARS = 2048
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_HEADER_BYTES = 32 * 1024
MAX_REDIRECTS = 3
MAX_TEXT_CHARS = 100_000
MAX_BLOCKS = 2000
MAX_JSON_DEPTH = 48
MAX_JSON_NODES = 50_000
MAX_XML_NODES = 20_000
MAX_RESULT_BYTES = 256 * 1024
MAX_SOURCES = 15
MAX_DOCUMENTS = 5
PASSAGE_CHARS = 900
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class Denied(ValueError):
    """A policy or resource refusal; the message is a fixed status code."""


# ---------------------------------------------------------------------------
# 1. URL and destination policy
# ---------------------------------------------------------------------------

_BLOCKED_V4 = tuple(ipaddress.ip_network(net) for net in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.0.2.0/24", "192.31.196.0/24", "192.52.193.0/24", "192.88.99.0/24",
    "192.168.0.0/16", "192.175.48.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
))
_GLOBAL_UNICAST_V6 = ipaddress.ip_network("2000::/3")
_BLOCKED_V6 = tuple(ipaddress.ip_network(net) for net in (
    "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48", "3ffe::/16", "3fff::/20",
))
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".home.arpa", ".intranet", ".onion")
_LABEL_RE = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")


def public_ip(value: str) -> str:
    """Return the canonical form of a publicly routable address, else refuse."""
    try:
        if "%" in value:
            raise ValueError
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise Denied("unsafe_destination") from None
    if ip.version == 4:
        allowed = not any(ip in net for net in _BLOCKED_V4)
    else:
        allowed = ip in _GLOBAL_UNICAST_V6 and not any(ip in net for net in _BLOCKED_V6)
    if not allowed or not ip.is_global:
        raise Denied("unsafe_destination")
    return str(ip)


@dataclass(frozen=True)
class URL:
    scheme: str
    host: str
    port: int
    path: str
    query: str

    @property
    def authority(self) -> str:
        return f"[{self.host}]" if ":" in self.host else self.host

    @property
    def target(self) -> str:
        return self.path + (f"?{self.query}" if self.query else "")

    @property
    def url(self) -> str:
        return urlunsplit((self.scheme, self.authority, self.path, self.query, ""))


def parse_url(raw: str) -> URL:
    """Strict absolute HTTP(S) URL on a default port with a public-looking host."""
    if (not isinstance(raw, str) or not raw or len(raw) > MAX_URL_CHARS
            or any(ord(c) <= 32 or ord(c) >= 127 for c in raw) or "\\" in raw
            or re.search(r"%(?:[01][0-9a-fA-F]|7[fF])|%(?![0-9a-fA-F]{2})", raw)):
        raise Denied("invalid_url")
    try:
        parts = urlsplit(raw)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise Denied("invalid_url") from None
    if (parts.scheme not in ("http", "https") or not host or "@" in parts.netloc
            or "%" in parts.netloc or parts.netloc.endswith(":")):
        raise Denied("invalid_url")
    default = 443 if parts.scheme == "https" else 80
    if port not in (None, default):
        raise Denied("invalid_url")
    host = host.lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (len(labels) < 2 or len(host) > 253 or not all(_LABEL_RE.fullmatch(label) for label in labels)
                or labels[-1].isdigit() or any(re.fullmatch(r"0x[0-9a-f]*", label) for label in labels)
                or host.endswith(_LOCAL_SUFFIXES)):
            raise Denied("unsafe_destination")
    else:
        host = public_ip(host)
    return URL(parts.scheme, host, default, parts.path or "/", parts.query)


def canonical_url(raw: str) -> str:
    """Percent-encode non-ASCII path/query characters, drop the fragment, validate.

    Internationalised host names are not supported and are refused.
    """
    if not isinstance(raw, str) or len(raw) > MAX_URL_CHARS:
        raise Denied("invalid_url")
    raw = raw.split("#", 1)[0]
    try:
        encoded = "".join(c if ord(c) < 128 else quote(c) for c in raw)
    except UnicodeError:
        raise Denied("invalid_url") from None
    return parse_url(encoded).url


# ---------------------------------------------------------------------------
# 2. Transport: one resolution per hop, connection pinned to the checked address
# ---------------------------------------------------------------------------

def _tls_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def resolve_public(url: URL, resolver=socket.getaddrinfo) -> str:
    rows = resolver(url.host, url.port, type=socket.SOCK_STREAM)
    # Every answer must be public; a mixed answer is refused as a whole.
    addresses = list(dict.fromkeys(public_ip(row[4][0]) for row in rows))
    if not addresses:
        raise Denied("unsafe_destination")
    # Prefer IPv4: broken IPv6 routes are common and there is only one attempt.
    return next((a for a in addresses if ":" not in a), addresses[0])


def _remaining(deadline: float, cap: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return min(cap, left)


def http_get(url: URL, ip: str, deadline: float):
    """One GET to a pre-validated address. Returns (status, location, content_type, body)."""
    sock = socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(_remaining(deadline, 3))
        sock.connect((ip, url.port))
        if ipaddress.ip_address(sock.getpeername()[0]) != ipaddress.ip_address(ip):
            raise Denied("unsafe_destination")
        sock.settimeout(_remaining(deadline, 5))
        if url.scheme == "https":
            sock = _tls_context().wrap_socket(sock, server_hostname=url.host)
        connection = http_client.HTTPConnection(url.host, url.port)
        connection.sock = sock
        connection.auto_open = 0  # never reconnect, which would resolve the name again
        connection.request("GET", url.target, headers={
            "Host": url.authority,
            "User-Agent": "Raven/1.0 (local assistant; read-only)",
            "Accept": ("text/html,application/xhtml+xml,application/json,application/rss+xml,"
                       "application/atom+xml,text/markdown,text/plain,application/xml;q=0.8"),
            "Accept-Encoding": "identity",
            "Connection": "close",
        })
        # http.client bounds each header line (64 KiB) and the header count (100) while parsing.
        response = connection.getresponse()
        with response:
            headers = response.headers
            if sum(len(k) + len(v) + 4 for k, v in headers.items()) > MAX_HEADER_BYTES:
                raise Denied("resource_limit")
            if response.status in _REDIRECT_STATUSES:
                locations = headers.get_all("Location") or []
                if len(locations) != 1:
                    raise Denied("invalid_redirect")
                return response.status, locations[0], None, b""
            if response.status != 200:
                return response.status, None, None, b""
            if (headers.get("Content-Encoding") or "identity").strip().lower() != "identity":
                raise Denied("unsupported_encoding")
            lengths = headers.get_all("Content-Length") or []
            if lengths and (len(lengths) != 1 or not lengths[0].strip().isdigit()
                            or headers.get("Transfer-Encoding")):
                raise Denied("invalid_framing")
            if lengths and int(lengths[0]) > MAX_BODY_BYTES:
                raise Denied("resource_limit")
            body = bytearray()
            while True:
                # read1 returns after one receive, so a slow drip cannot outlast the deadline.
                sock_timeout = _remaining(deadline, 5)
                with suppress(OSError):
                    sock.settimeout(sock_timeout)
                chunk = response.read1(16384)
                if not chunk:
                    break
                body += chunk
                if len(body) > MAX_BODY_BYTES:
                    raise Denied("resource_limit")
            if lengths and len(body) != int(lengths[0]):
                raise Denied("invalid_framing")
            return 200, None, headers.get("Content-Type", ""), bytes(body)
    finally:
        sock.close()


def _redirect_allowed(initial: URL, previous: URL, target: URL) -> bool:
    """Same origin, or the same site upgrading to HTTPS / toggling a www label."""
    if previous.scheme == "https" and target.scheme != "https":
        return False
    if (target.scheme, target.host) == (initial.scheme, initial.host):
        return True
    return target.scheme == "https" and target.host.removeprefix("www.") == initial.host.removeprefix("www.")


def fetch(raw: str, deadline: float, *, resolver=socket.getaddrinfo, request=http_get,
          max_requests: int = MAX_REDIRECTS + 1) -> dict:
    """Follow at most MAX_REDIRECTS hops. `resolver`/`request` exist for offline tests."""
    requests = 0
    try:
        initial = current = parse_url(raw)
        seen: set[str] = set()
        for _ in range(min(max_requests, MAX_REDIRECTS + 1)):
            if current.url in seen:
                raise Denied("redirect_loop")
            seen.add(current.url)
            ip = resolve_public(current, resolver)
            _remaining(deadline, 1)
            requests += 1
            status, location, content_type, body = request(current, ip, deadline)
            if status in _REDIRECT_STATUSES:
                target = parse_url(urljoin(current.url, location))
                if not _redirect_allowed(initial, current, target):
                    raise Denied("redirect_denied")
                current = target
                continue
            if status != 200:
                return {"status": "blocked" if status in (401, 403, 429, 451) else "http_error",
                        "http_status": status, "requests": requests}
            return {"status": "ok", "final_url": current.url, "content_type": content_type,
                    "body": body, "requests": requests}
        return {"status": "redirect_limit", "requests": requests}
    except Denied as error:
        return {"status": str(error), "requests": requests}
    except TimeoutError:
        return {"status": "timeout", "requests": requests}
    except ssl.SSLError:
        return {"status": "tls_error", "requests": requests}
    except (OSError, http_client.HTTPException, UnicodeError, ValueError):
        return {"status": "transport_error", "requests": requests}


# ---------------------------------------------------------------------------
# 3. Extraction
# ---------------------------------------------------------------------------

_SPECIAL_TAG_RE = re.compile(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]")


def neutralize(text: str) -> str:
    """Drop invisible control characters and break chat-template control tokens."""
    text = "".join(c for c in text if c in "\n\t" or not category(c).startswith("C"))
    text = text.replace("<|", "< |").replace("|>", "| >")
    return _SPECIAL_TAG_RE.sub(
        lambda m: f"< {m.group(1)}" if m.group(1) is not None else f"[ {m.group(2)}]", text)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _decode(body: bytes, content_type: str) -> str:
    match = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type or "", re.I)
    if not match:
        match = re.search(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?([\w.:-]+)", body[:4096], re.I)
    name = "utf-8"
    if match:
        declared = match.group(1)
        declared = declared.decode("ascii") if isinstance(declared, bytes) else declared
        with suppress(LookupError, ValueError):
            info = codecs.lookup(declared)
            # Only ordinary text codecs; never transforms such as zlib or rot13.
            if getattr(info, "_is_text_encoding", True) and info.name not in ("utf-7", "undefined"):
                name = info.name
    if name == "utf-8":
        name = "utf-8-sig"
    return body.decode(name, errors="replace")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Denied("parse_error")
        result[key] = value
    return result


def _no_constant(_value):
    raise Denied("parse_error")


def bounded_json(text: str):
    depth = count = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            count += 1
            if depth > MAX_JSON_DEPTH:
                raise Denied("resource_limit")
        elif char in "]}":
            depth -= 1
        elif char in ",:":
            count += 1
        if count > MAX_JSON_NODES:
            raise Denied("resource_limit")
    try:
        # Numbers keep their source spelling.
        return json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_no_constant,
                          parse_float=str, parse_int=str)
    except (ValueError, RecursionError):
        raise Denied("parse_error") from None


def _json_blocks(value, path: str, blocks: list) -> None:
    """One block per object keeps an item's fields together."""
    if len(blocks) >= MAX_BLOCKS:
        return
    if isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        scalars, nested = [], []
        for key, item in items:
            (nested if isinstance(item, (dict, list)) else scalars).append((key, item))
        if scalars:
            text = "; ".join(f"{key}: {item if isinstance(item, str) else json.dumps(item)}"
                             for key, item in scalars)
            blocks.append(("json", f"{path} {text}".strip() if path else text))
        for key, item in nested:
            _json_blocks(item, f"{path}.{key}" if path else str(key), blocks)
    else:
        blocks.append(("json", f"{path}: {value}" if path else str(value)))


def _feed(text: str):
    from xml.etree import ElementTree
    from xml.parsers import expat

    def refuse(*_args):
        raise Denied("parse_error")

    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    guard = expat.ParserCreate()
    guard.StartDoctypeDeclHandler = refuse  # no DTD means no entity declarations at all
    guard.EntityDeclHandler = refuse
    try:
        guard.Parse(text, True)
        root = ElementTree.fromstring(text)
    except (expat.ExpatError, ElementTree.ParseError, ValueError):
        raise Denied("parse_error") from None
    if sum(1 for _ in root.iter()) > MAX_XML_NODES:
        raise Denied("resource_limit")
    title, blocks, dates = "", [], []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "title" and not title:
            title = _squash("".join(node.itertext()))
        if tag not in ("item", "entry"):
            continue
        lines = []
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name not in ("title", "link", "description", "summary", "content", "pubDate",
                            "published", "updated", "author"):
                continue
            value = _squash("".join(child.itertext())) or child.get("href", "")
            value = _squash(re.sub(r"<[^>]{0,500}>", " ", value))[:600]
            if not value:
                continue
            lines.append(f"{name}: {value}")
            if name in ("pubDate", "published", "updated"):
                dates.append(("item_updated" if name == "updated" else "item_published", value, name))
        if lines:
            blocks.append(("item", "\n".join(lines)))
    return title, blocks, dates


_DROP_XPATH = (
    "//script|//style|//template|//noscript|//iframe|//svg|//nav|//footer|//aside|//button|//select"
    "|//*[@hidden]|//*[@aria-hidden='true']|//*[@role='navigation']"
    "|//*[contains(translate(@style,' ',''),'display:none')]"
)
_BLOCK_TAGS = frozenset((
    "address", "article", "blockquote", "body", "br", "caption", "center", "dd", "div", "dl", "dt",
    "figcaption", "figure", "form", "header", "hr", "li", "main", "ol", "p", "section", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul", "details", "summary",
))
_HEADINGS = frozenset(("h1", "h2", "h3", "h4", "h5", "h6"))


def _html_dates(root) -> list:
    dates = []
    keys = {"article:published_time": "published", "og:article:published_time": "published",
            "datepublished": "published", "article:modified_time": "modified", "datemodified": "modified"}
    for node in root.xpath("//meta[@content]|//time[@datetime]"):
        key = (node.get("property") or node.get("name") or node.get("itemprop") or "").lower()
        if key in keys:
            dates.append((keys[key], node.get("content") or node.get("datetime"), f"meta:{key}"))
    for node in root.xpath("//script[@type='application/ld+json']")[:20]:
        try:
            data = bounded_json(node.text or "")
        except Denied:
            continue
        queue = data[:100] if isinstance(data, list) else [data]
        for record in queue:
            if not isinstance(record, dict):
                continue
            if isinstance(record.get("@graph"), list) and len(queue) < 200:
                queue.extend(record["@graph"][:100])
            kinds = record.get("@type")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if not any(isinstance(k, str) and k.endswith(("Article", "BlogPosting")) for k in kinds):
                continue
            for name, kind in (("datePublished", "published"), ("dateModified", "modified")):
                if isinstance(record.get(name), str):
                    dates.append((kind, record[name], f"jsonld:{name}"))
    return dates


def _table_blocks(table, add) -> None:
    rows = table.xpath("./tr|./thead/tr|./tbody/tr|./tfoot/tr")
    header: list[str] = []
    skip = None
    for index, row in enumerate(rows):
        if row is skip:
            continue
        cells = [_squash(cell.text_content()) for cell in row.xpath("./th|./td")]
        if not any(cells):
            continue
        if not header and not row.xpath("./td"):
            header = cells
            add("row", " | ".join(cells))
            continue
        if header and len(cells) == len(header):
            text = " | ".join(f"{h}: {c}" if h else c for h, c in zip(header, cells) if c)
        else:
            text = " | ".join(c for c in cells if c)
        classes = (row.get("class") or "").split()
        if "athing" in classes and "comtr" not in classes and index + 1 < len(rows):
            # Hacker News splits one story across two rows; keep title, score and time together.
            skip = rows[index + 1]
            text += " | " + _squash(skip.text_content())
            stamp = skip.xpath(".//*[contains(@class,'age')]/@title")
            if stamp:
                text += f" | posted {stamp[0].split()[0]}Z"
        add("row", text)


def _html(text: str):
    from lxml import etree, html

    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    parser = html.HTMLParser(no_network=True, huge_tree=False, recover=True, remove_comments=True)
    try:
        root = html.document_fromstring(text, parser=parser)
    except (etree.ParserError, ValueError):
        raise Denied("parse_error") from None
    title = _squash(root.findtext(".//title") or "")
    dates = _html_dates(root)
    for node in root.xpath(_DROP_XPATH):
        if node.getparent() is not None:
            node.drop_tree()
    body = root.find("body")
    scope = body if body is not None else root
    total = len(_squash(scope.text_content()))
    for path, share in ((".//main|.//*[@role='main']", 0.25), (".//article", 0.4)):
        found = scope.xpath(path)
        if len(found) == 1 and len(_squash(found[0].text_content())) >= share * total:
            scope = found[0]
            break

    blocks: list = []
    buffer: list[str] = []

    def add(kind: str, value: str) -> None:
        if value.strip() and len(blocks) <= MAX_BLOCKS:
            blocks.append((kind, value))

    def flush(kind: str = "paragraph") -> None:
        add(kind, _squash("".join(buffer)))
        buffer.clear()

    def walk(node, depth: int) -> None:
        tag = node.tag
        if not isinstance(tag, str) or depth > 200:
            return
        if tag in _HEADINGS:
            flush()
            add("heading", _squash(node.text_content()))
            return
        if tag == "pre":
            flush()
            add("code", node.text_content().strip("\n"))
            return
        if tag == "table" and node.find(".//table") is None:
            flush()
            _table_blocks(node, add)
            return
        block = tag in _BLOCK_TAGS
        if block:
            flush()
        buffer.append(node.text or "")
        for child in node:
            walk(child, depth + 1)
            buffer.append(child.tail or "")
        if tag == "time" and (stamp := node.get("datetime")):
            buffer.append(f" ({stamp})")
        if block:
            flush("item" if tag == "li" else "paragraph")

    walk(scope, 0)
    flush()
    return title, blocks, dates


def _plain(text: str):
    blocks: list = []
    current: list[str] = []
    fenced = False

    def flush(kind: str) -> None:
        if any(line.strip() for line in current):
            blocks.append((kind, "\n".join(current).strip("\n")))
        current.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if not fenced:
                flush("paragraph")
            current.append(line)
            if fenced:
                flush("code")
            fenced = not fenced
        elif fenced:
            current.append(line)
        elif re.match(r"#{1,6}\s", line):
            flush("paragraph")
            blocks.append(("heading", line.lstrip("#").strip()))
        elif not line.strip():
            flush("paragraph")
        else:
            current.append(line)
    flush("code" if fenced else "paragraph")
    return "", blocks, []


def extract(body: bytes, content_type: str) -> dict:
    """Normalise a fetched document into ordered (kind, text) blocks plus date signals."""
    if len(body) > MAX_BODY_BYTES:
        raise Denied("resource_limit")
    media = (content_type or "").split(";", 1)[0].strip().lower()
    text = _decode(body, content_type)
    if media in ("", "application/octet-stream"):
        if b"\0" in body[:4096]:
            raise Denied("unsupported_content")
        head = text.lstrip()[:512].lower()
        media = ("text/html" if head.startswith(("<!doctype html", "<html")) else
                 "application/xml" if head.startswith(("<?xml", "<rss", "<feed")) else
                 "application/json" if head.startswith(("{", "[")) else "text/plain")
    if media == "application/json" or media.endswith("+json"):
        title, blocks, dates, method = "", [], [], "json"
        _json_blocks(bounded_json(text), "", blocks)
    elif media in ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml"):
        (title, blocks, dates), method = _feed(text), "feed"
    elif media in ("text/html", "application/xhtml+xml"):
        (title, blocks, dates), method = _html(text), "html"
    elif media in ("text/plain", "text/markdown", "text/x-markdown"):
        (title, blocks, dates), method = _plain(text), "text"
    else:
        raise Denied("unsupported_content")

    kept, room, partial = [], MAX_TEXT_CHARS, "�" in text
    for kind, value in blocks:
        value = neutralize(value)
        if not value.strip():
            continue
        if len(kept) >= MAX_BLOCKS or len(value) > room:
            partial = True
            if len(kept) < MAX_BLOCKS and room > 500:
                kept.append((kind, value[:room]))
            break
        kept.append((kind, value))
        room -= len(value)
    title = neutralize(title)[:200]
    if not kept:
        raise Denied("empty_content")
    if re.search(r"(?i)^(just a moment|attention required|access denied|are you a robot)", title) \
            and sum(len(v) for _, v in kept) < 2000:
        raise Denied("blocked")
    return {"title": title, "blocks": kept, "method": method, "partial": partial,
            "dates": [(k, neutralize(str(raw))[:100], p) for k, raw, p in dates[:32]]}


# ---------------------------------------------------------------------------
# 4. Passages and lexical search
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"--?\w[\w-]*|\w+(?:[._-]\w+)*")
_STOPWORDS = frozenset((
    "a an and are as at be by can do does for from how i in is it its of on or that the this to was "
    "what when where which who why will with you your me my about tell please "
    "ada adalah akan apa apakah atau bagaimana berapa dan dari dengan di ini itu ke pada saya "
    "tentang tolong untuk yang bagi boleh ialah kepada mana siapa"
).split())


def terms(text: str) -> set[str]:
    found: set[str] = set()
    for token in _WORD_RE.findall(normalize("NFKC", text).casefold()):
        found.add(token)
        found.update(part for part in re.split(r"[-_.]+", token) if len(part) > 1)
    return found - _STOPWORDS


@dataclass(frozen=True)
class Passage:
    start: int
    end: int
    text: str
    heading: str


def passages(blocks, size: int = PASSAGE_CHARS) -> tuple[str, tuple[Passage, ...]]:
    """Slice the immutable normalised text at block boundaries; offsets index that text."""
    text = "\n".join(value for _, value in blocks)
    spans: list[tuple[int, int, str]] = []
    heading, offset, start, end = "", 0, None, 0

    def close() -> None:
        nonlocal start
        if start is not None:
            spans.append((start, end, heading))
            start = None

    for kind, value in blocks:
        stop = offset + len(value)
        if kind == "heading":
            close()
            heading = value[:200]
        if start is not None and stop - start > size:
            close()
        if len(value) > size:
            close()
            position = offset
            while position < stop:
                cut = min(position + size, stop)
                if cut < stop:
                    boundary = max(text.rfind("\n", position, cut), text.rfind(" ", position, cut))
                    if boundary > position + size // 2:
                        cut = boundary + 1
                spans.append((position, cut, heading))
                position = cut
        else:
            if start is None:
                start = offset
            end = stop
        offset = stop + 1
    close()
    return text, tuple(Passage(a, b, text[a:b], h) for a, b, h in spans)


def rank(items: tuple[Passage, ...], query: str) -> list[int]:
    """Indices of matching passages, best first: exact phrase, identifiers, term coverage."""
    wanted = terms(query)
    if not wanted:
        return []
    phrase = _squash(normalize("NFKC", query).casefold())
    identifiers = {t for t in wanted if re.search(r"[-_.\d]", t)}
    sets = [terms(p.text) for p in items]
    count = len(items)
    # Rare words say more about a passage than words that occur everywhere in the document.
    weight = {t: math.log(1 + count / (1 + sum(t in s for s in sets))) for t in wanted}
    total = sum(weight.values())
    scored = []
    for index, passage in enumerate(items):
        matched = wanted & sets[index]
        heading = wanted & terms(passage.heading)
        if not matched and not heading:
            continue
        score = sum(weight[t] for t in matched) / total + 0.35 * sum(weight[t] for t in heading) / total
        score += len(identifiers & sets[index])
        if len(wanted) > 1 and phrase in _squash(normalize("NFKC", passage.text).casefold()):
            score += 2
        scored.append((-score, index))
    return [index for _, index in sorted(scored)]


def select(items: tuple[Passage, ...], query: str, budget_chars: int) -> list[Passage]:
    """Best passages within a character budget, returned in document order.

    Without a query match the leading passages are returned; the caller reports that.
    """
    order = rank(items, query) or range(len(items))
    chosen, used = [], 0
    for index in order:
        size = len(items[index].text)
        if used + size > budget_chars:
            if not chosen and budget_chars >= 200:
                p = items[index]
                return [Passage(p.start, p.start + budget_chars, p.text[:budget_chars], p.heading)]
            continue
        chosen.append(index)
        used += size
    return [items[index] for index in sorted(chosen)]


# ---------------------------------------------------------------------------
# 5. Dates
# ---------------------------------------------------------------------------

_WINDOW_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
FRESHNESS = ("any", "today", *_WINDOW_DAYS)


def window(freshness: str, now: datetime) -> tuple[datetime, datetime] | None:
    """Acceptance window for an aware local `now`; None means unrestricted."""
    if freshness == "any":
        return None
    if freshness == "today":
        return datetime.combine(now.date(), day_time.min, now.tzinfo), now
    return now - timedelta(days=_WINDOW_DAYS[freshness]), now


def date_interval(raw: str) -> tuple[datetime, datetime] | None:
    """Earliest and latest instant a reported date can mean."""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
            return day - timedelta(hours=14), day + timedelta(hours=36)
        if re.match(r"\d{4}-\d{2}-\d{2}[T ]", value):
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            stamp = parsedate_to_datetime(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp - timedelta(hours=14), stamp + timedelta(hours=12)
        return stamp, stamp
    except (ValueError, TypeError, OverflowError):
        return None


def date_status(raws, bounds: tuple[datetime, datetime]) -> str:
    """within | outside | ambiguous | conflicting | undated, for publication dates only."""
    intervals = [i for i in map(date_interval, raws) if i is not None]
    if not intervals:
        return "undated"
    verdicts = set()
    for low, high in intervals:
        if low >= bounds[0] and high <= bounds[1] + timedelta(minutes=5):
            verdicts.add("within")
        elif high < bounds[0] or low > bounds[1] + timedelta(minutes=5):
            verdicts.add("outside")
        else:
            verdicts.add("ambiguous")
    return verdicts.pop() if len(verdicts) == 1 else "conflicting"


# ---------------------------------------------------------------------------
# 6. Turn-scoped source store
# ---------------------------------------------------------------------------

@dataclass
class Source:
    id: int
    url: str
    title: str
    origin: str  # user_url | search_hit | trusted_alias
    published: tuple[str, ...] = ()
    document: dict | None = None
    text: str = ""
    passages: tuple[Passage, ...] = ()
    failed: str = ""
    cached_at: float | None = None
    retrieved_at: str | None = None


@dataclass
class Store:
    """Sources the controller has authorised. Model text never adds one."""

    sources: dict[int, Source] = field(default_factory=dict)
    keys: dict[str, int] = field(default_factory=dict)
    next_id: int = 1
    rolling: bool = False
    protected: set[int] = field(default_factory=set)

    def fork(self, *, ttl_seconds: float = 300.0, refresh: bool = False) -> Store:
        """Isolated turn state; immutable document bodies are shared, never mutated."""
        now = time.monotonic()
        result = Store(next_id=self.next_id, rolling=True)
        for sid, source in self.sources.items():
            copy = replace(source, failed="")
            if copy.document is not None and (
                refresh or copy.cached_at is None or now - copy.cached_at >= ttl_seconds
            ):
                result.clear_document(copy)
            result.sources[sid] = copy
            result.keys[copy.url] = sid
        return result

    @staticmethod
    def clear_document(source: Source) -> None:
        source.document = None
        source.text = ""
        source.passages = ()
        source.cached_at = None
        source.retrieved_at = None
        source.published = ()

    def retain(self, ids: set[int]) -> None:
        for sid in tuple(self.sources):
            if sid not in ids:
                del self.keys[self.sources.pop(sid).url]
                self.protected.discard(sid)

    def register(self, raw: str, title: str, origin: str, published=()) -> Source | None:
        try:
            url = canonical_url(raw)
        except Denied:
            return None
        if url in self.keys:
            source = self.sources[self.keys[url]]
            if self.rolling and origin == "search_hit" and source.id not in self.protected:
                source.title = title or source.title
                source.published = tuple(published) + tuple(
                    raw for kind, raw, _ in (source.document or {}).get("dates", ())
                    if kind == "published"
                )
            self.protected.add(source.id)
            return source
        if len(self.sources) >= MAX_SOURCES:
            victim = next((sid for sid in self.sources if sid not in self.protected), None)
            if not self.rolling or victim is None:
                return None
            self.retain(set(self.sources) - {victim})
        if self.next_id > 999999:
            return None
        source = Source(self.next_id, url, title, origin, tuple(published))
        self.next_id += 1
        self.sources[source.id] = source
        self.keys[url] = source.id
        self.protected.add(source.id)
        return source

    def resolve(self, target: str) -> Source:
        """A source ID such as "3", or exactly an already-authorised URL."""
        if re.fullmatch(r"[1-9][0-9]{0,5}", target):
            sid = int(target)
        else:
            sid = self.keys.get(canonical_url(target))
            if sid is None:
                raise Denied("authorization_denied")
        if sid not in self.sources:
            raise Denied("unknown_source")
        return self.sources[sid]

    def attach(self, source: Source, document: dict) -> None:
        if source.document is not None:
            raise Denied("immutable_document")
        if sum(s.document is not None for s in self.sources.values()) >= MAX_DOCUMENTS:
            victim = next((s for s in self.sources.values()
                           if s.id not in self.protected and s.document is not None), None)
            if not self.rolling or victim is None:
                raise Denied("resource_limit")
            self.clear_document(victim)
        source.text, source.passages = passages(document["blocks"])
        source.document = document
        source.cached_at = time.monotonic()
        source.retrieved_at = datetime.now(timezone.utc).isoformat()
        source.title = source.title or document["title"]
        source.published += tuple(raw for kind, raw, _ in document["dates"] if kind == "published")


# ---------------------------------------------------------------------------
# 7. Worker process
# ---------------------------------------------------------------------------

def _limit_resources(seconds: float) -> None:
    with suppress(ImportError, OSError, ValueError):
        import resource

        cpu = int(seconds) + 2
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if sys.platform.startswith("linux"):  # macOS does not enforce an address-space limit
            resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))


def run_fetch(raw: str, seconds: float, **transport) -> dict:
    result = fetch(raw, time.monotonic() + seconds, **transport)
    if result["status"] != "ok":
        return result
    body = result.pop("body")
    try:
        document = extract(body, result.pop("content_type"))
    except Denied as error:
        return {"status": str(error), "requests": result["requests"]}
    except ImportError:
        return {"status": "missing_dependency", "requests": result["requests"]}
    document["sha256"] = hashlib.sha256(body).hexdigest()
    return {**result, "document": document}


def encode_result(result: dict) -> bytes:
    """Serialise within the IPC cap, dropping trailing blocks (and saying so) if needed."""
    while True:
        data = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8", "replace")
        if len(data) < MAX_RESULT_BYTES:
            return data
        blocks = result["document"]["blocks"]
        if len(blocks) == 1:
            return b'{"status": "resource_limit", "requests": 1}'
        result["document"]["blocks"] = blocks[: len(blocks) * 3 // 4]
        result["document"]["partial"] = True


def main() -> int:
    try:
        request = json.loads(sys.stdin.buffer.read(65_536).decode("utf-8"))
        seconds = min(15.0, max(0.1, float(request["seconds"])))
        _limit_resources(seconds)
        if request.get("lib_dir"):
            sys.path.insert(0, request["lib_dir"])
        result = run_fetch(request["url"], seconds, max_requests=int(request.get("max_requests", 4)))
        sys.stdout.buffer.write(encode_result(result))
    except Exception:  # the parent only ever sees a fixed status, never parser internals
        sys.stdout.buffer.write(b'{"status": "worker_error", "requests": 1}')
    sys.stdout.buffer.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
