"""Public-web page reading: URL policy, pinned transport and the isolated fetch worker.

The parent never parses page bytes. A worker process (`python -I -B`) resolves,
connects to the checked address, follows bounded same-site redirects, extracts
text and returns one bounded JSON document.
"""
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
import hashlib
from http import client as http_client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from .extract import MAX_BLOCKS, MAX_BODY_BYTES, Denied, extract

MAX_URL_CHARS = 2048
MAX_HEADER_BYTES = 32 * 1024
MAX_REDIRECTS = 3
MAX_RESULT_BYTES = 256 * 1024
FETCH_DEADLINE_SECONDS = 12.0
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


# ---------------------------------------------------------------------------
# URL and destination policy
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
# Transport: one resolution per hop, connection pinned to the checked address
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
# Worker process (runs isolated; the parent only sees fixed statuses)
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



def _worker_main() -> int:
    try:
        request = json.loads(sys.stdin.buffer.read(65_536).decode("utf-8"))
        seconds = min(FETCH_DEADLINE_SECONDS, max(0.1, float(request["seconds"])))
        _limit_resources(seconds)
        if request.get("lib_dir"):
            sys.path.insert(0, request["lib_dir"])
        result = run_fetch(request["url"], seconds, max_requests=int(request.get("max_requests", 4)))
        sys.stdout.buffer.write(encode_result(result))
    except Exception:  # never expose parser internals to the parent
        sys.stdout.buffer.write(b'{"status": "worker_error", "requests": 1}')
    sys.stdout.buffer.flush()
    os._exit(0)


# ---------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------

def _fetch_worker_command() -> list[str]:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    bootstrap = ("import sys; sys.path.insert(0, sys.argv[1]); "
                 "from raven.tools.web import _worker_main; raise SystemExit(_worker_main())")
    return [sys.executable, "-I", "-B", "-c", bootstrap, root]


def _valid_document(document: object) -> bool:
    if not isinstance(document, dict) or not isinstance(document.get("title"), str):
        return False
    blocks, dates = document.get("blocks"), document.get("dates")
    return (isinstance(blocks, list) and 0 < len(blocks) <= MAX_BLOCKS and isinstance(dates, list)
            and all(isinstance(b, list) and len(b) == 2 and all(isinstance(v, str) for v in b) for b in blocks)
            and all(isinstance(d, list) and len(d) == 3 and all(isinstance(v, str) for v in d) for d in dates))


def _execute_web_fetch(url: str, *, lib_dir: str, deadline_seconds: float = FETCH_DEADLINE_SECONDS,
                       max_requests: int = MAX_REDIRECTS + 1,
                       cancel_event: threading.Event | None = None,
                       child_poll: Callable[[], int | None] | None = None) -> dict:
    """Fetch and extract one authorized URL in an isolated worker."""
    from .web_search import _run_worker

    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    payload = json.dumps({"url": url, "seconds": deadline_seconds,
                          "max_requests": max_requests, "lib_dir": lib_dir}).encode("utf-8")
    outcome, raw = _run_worker(_fetch_worker_command(), payload, deadline_seconds=deadline_seconds,
                               output_cap=MAX_RESULT_BYTES, cancel_event=cancel_event,
                               child_poll=child_poll)
    if outcome != "ok":
        return {"status": "timeout" if outcome == "timeout" else "resource_limit"}
    try:
        result = json.loads(raw.decode("utf-8"))
        status = result["status"]
        if not isinstance(status, str) or (status == "ok" and not _valid_document(result["document"])):
            raise ValueError
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, RecursionError):
        return {"status": "worker_error"}
    return result
