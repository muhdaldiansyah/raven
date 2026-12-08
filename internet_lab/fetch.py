"""Iteration 003: isolated candidate public HTTP transport.

Not a production API. Caller must authorize exact initial URL before invocation.
Cross-origin redirects are intentionally denied. No proxy/cookies/credentials.
"""
from dataclasses import dataclass
import ipaddress
import multiprocessing as mp
import re
import socket
import time
from urllib.parse import urlsplit, urlunsplit, urljoin

MAX_BODY = 1024 * 1024
MAX_HEADERS = 32768
MAX_REDIRECTS = 3
REDIRECTS = {301, 302, 303, 307, 308}
HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I)

class Denied(ValueError):
    pass

def public_ip(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise Denied("unsafe_destination") from None
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network("64:ff9b:1::/48"):
            raise Denied("unsafe_destination")
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or
            ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_private):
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
    def origin(self):
        return self.scheme, self.host, self.port

    @property
    def authority(self):
        return "[" + self.host + "]" if ":" in self.host else self.host

    @property
    def target(self):
        return self.path + ("?" + self.query if self.query else "")

    @property
    def url(self):
        return urlunsplit((self.scheme, self.authority, self.path, self.query, ""))

def parse_url(raw):
    if (not isinstance(raw, str) or not raw or len(raw) > 2048 or
            any(ord(c) <= 32 or ord(c) >= 127 for c in raw) or "\\" in raw or
            re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)", raw, re.I) or
            re.search(r"%(?![0-9a-fA-F]{2})", raw)):
        raise Denied("invalid_url")
    try:
        p = urlsplit(raw)
        host = p.hostname
        if (p.scheme not in ("http", "https") or not host or
                p.username is not None or p.password is not None or
                "%" in p.netloc or p.netloc.endswith(":")):
            raise Denied("invalid_url")
        default = 443 if p.scheme == "https" else 80
        if p.port is not None and p.port != default:
            raise Denied("invalid_url")
        host = host.lower()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            labels = host.split(".")
            if (len(labels) < 2 or len(host) > 253 or not all(HOST.fullmatch(x) for x in labels)
                    or labels[-1].isdigit() or any(x.startswith("0x") for x in labels)):
                raise Denied("invalid_url")
        else:
            host = public_ip(host)
        # Do not silently collapse a syntactically present empty query.
        if "?" in raw.split("#", 1)[0] and not p.query:
            raise Denied("invalid_url")
        return URL(p.scheme, host, default, p.path or "/", p.query)
    except ValueError as e:
        if isinstance(e, Denied):
            raise
        raise Denied("invalid_url") from None

def resolve_public(url, resolver=socket.getaddrinfo):
    rows = resolver(url.host, url.port, type=socket.SOCK_STREAM)
    addresses = sorted({public_ip(row[4][0]) for row in rows})
    if not addresses:
        raise Denied("unsafe_destination")
    return addresses[0]

@dataclass(frozen=True)
class FetchResult:
    status: str
    final_url: str | None = None
    content_type: str | None = None
    body: bytes = b""
    attempts: int = 0

def _request(url, ip, deadline):
    import urllib3
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    timeout = urllib3.Timeout(connect=min(3, remaining), read=min(3, remaining), total=remaining)
    if url.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(ip, port=url.port,
            server_hostname=url.host, assert_hostname=url.host, cert_reqs="CERT_REQUIRED",
            timeout=timeout, retries=False)
    else:
        pool = urllib3.HTTPConnectionPool(ip, port=url.port, timeout=timeout, retries=False)
    try:
        response = pool.urlopen("GET", url.target, headers={
            "Host": url.authority, "Accept-Encoding": "identity",
            "Accept": "text/html,application/json,application/rss+xml,application/atom+xml,text/plain,text/markdown,application/xml",
            "User-Agent": "RavenInternetLab/1.0",
        }, redirect=False, retries=False, preload_content=False, decode_content=False)
        try:
            headers = response.headers
            if sum(len(k)+len(v)+4 for k,v in headers.items()) > MAX_HEADERS:
                raise Denied("resource_limit")
            if response.status in REDIRECTS:
                locations = headers.getlist("Location")
                if len(locations) != 1:
                    raise Denied("invalid_redirect")
                return response.status, locations[0], None, b""
            if response.status != 200:
                return response.status, None, None, b""
            if headers.get("Content-Encoding", "identity").lower().strip() != "identity":
                raise Denied("unsupported_encoding")
            lengths = headers.getlist("Content-Length")
            if lengths and (len(lengths) != 1 or not lengths[0].isdigit() or int(lengths[0]) > MAX_BODY):
                raise Denied("resource_limit")
            if lengths and headers.get("Transfer-Encoding"):
                raise Denied("invalid_framing")
            body = bytearray()
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                chunk = response.read(min(16384, MAX_BODY+1-len(body)), decode_content=False)
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_BODY:
                    raise Denied("resource_limit")
            if lengths and len(body) != int(lengths[0]):
                raise Denied("invalid_framing")
            return response.status, None, headers.get("Content-Type", ""), bytes(body)
        finally:
            response.close()
    finally:
        pool.close()

def fetch_authorized(raw, deadline, *, resolver=socket.getaddrinfo, request=_request, grant=4):
    """Internal worker routine. Test-only dependency injection; never exposed to model."""
    attempts = 0
    try:
        initial = parse_url(raw)
        current = initial
        seen = set()
        for _ in range(min(grant, MAX_REDIRECTS+1)):
            if time.monotonic() >= deadline:
                raise TimeoutError
            if current.origin != initial.origin:
                raise Denied("authorization_denied")
            if current.url in seen:
                raise Denied("redirect_loop")
            seen.add(current.url)
            ip = resolve_public(current, resolver)
            attempts += 1
            status, location, ctype, body = request(current, ip, deadline)
            if status in REDIRECTS:
                if not location:
                    raise Denied("invalid_redirect")
                current = parse_url(urljoin(current.url, location))
                continue
            if status != 200:
                return FetchResult("blocked" if status in (401,403,429) else "http_error", attempts=attempts)
            if len(body) > MAX_BODY:
                raise Denied("resource_limit")
            return FetchResult("ok", current.url, ctype, body, attempts)
        return FetchResult("redirect_or_budget_limit", attempts=attempts)
    except Denied as error:
        return FetchResult(str(error), attempts=attempts)
    except TimeoutError:
        return FetchResult("timeout", attempts=attempts)
    except Exception:
        return FetchResult("transport_error", attempts=attempts)

def _worker(pipe, raw, seconds, grant):
    try:
        pipe.send(fetch_authorized(raw, time.monotonic()+seconds, grant=grant))
    finally:
        pipe.close()

def isolated_fetch(raw, *, authorized_urls, seconds=10, grant=4, cancelled=lambda: False):
    """Exact capability check before process creation. Conservative debit on failure."""
    if raw not in authorized_urls:
        return FetchResult("authorization_denied")
    try:
        parse_url(raw)
    except Denied as error:
        return FetchResult(str(error))
    if not 0 < seconds <= 15 or not 1 <= grant <= 4:
        raise ValueError("invalid budget")
    if cancelled():
        return FetchResult("cancelled")
    context = mp.get_context("spawn")
    recv, send = context.Pipe(duplex=False)
    proc = context.Process(target=_worker, args=(send, raw, seconds, grant), daemon=True)
    deadline = time.monotonic()+seconds
    started = False
    try:
        proc.start()
        started = True
        send.close()
        while time.monotonic() < deadline:
            if cancelled():
                return FetchResult("cancelled", attempts=grant)
            if recv.poll(min(.05, max(0, deadline-time.monotonic()))):
                result = recv.recv()
                return result if isinstance(result, FetchResult) else FetchResult("worker_error", attempts=grant)
            if not proc.is_alive():
                return FetchResult("worker_error", attempts=grant)
        return FetchResult("timeout", attempts=grant)
    except (EOFError, OSError):
        return FetchResult("worker_error", attempts=grant)
    finally:
        send.close()
        recv.close()
        if started:
            if proc.is_alive():
                proc.terminate()
            proc.join(.5)
            if proc.is_alive():
                proc.kill()
                proc.join()
            proc.close()
