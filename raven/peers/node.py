"""Iroh endpoint for friends on the LAN or, with the owner's consent, across the internet.

LAN mode keeps relays and address lookup disabled. Internet mode adds n0's public relays and signed
address lookup, so friends are dialed by endpoint ID alone. Iroh hole-punches a direct path when it
can and otherwise keeps the end-to-end encrypted relay path. Every request stays authorized by the
peer's verified identity: friendship for messages, an invitation or LAN presence for pairing.
"""
import asyncio
from collections import deque
from contextlib import suppress
from importlib.metadata import version
from ipaddress import IPv6Network, ip_address
import json
import re
import secrets
import socket
import time

import iroh

from raven.errors import RavenError
from raven.owner.store import clean
from raven.text import _sanitize
from .discovery import DISCOVERY_PORT, LocalDiscovery, local_ipv4, same_lan, valid_endpoint_id
from .pairing import PairingManager, confirm_mac, verify_confirm_mac
from .store import Book

CONTROL = b"raven/friends/1"
LIMIT = 16384
AI_REQUEST_LIMIT = 2048
AI_REPLY_LIMIT = 4096
AI_FRAME_LIMIT = 8192
TIMEOUT = 8
QUICK = 2.0  # A reused friend connection must answer this fast, or it is replaced once.
RELAY_WAIT = 5.0  # /online waits this long for a home relay, then continues on the LAN.
PRESENCE = 60.0  # A verified friend request is evidence they are up for this long.
AI_TIMEOUT = 45
AI_RATE_WINDOW = 60.0
PAIR_FRAME_LIMIT = 2048


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("192.0.2.1", 9))
        return sock.getsockname()[0]


def local(host):
    return local_ipv4(host)


def _valid_addr(text):
    if not isinstance(text, str) or ":" not in text or text.startswith("["):
        return False
    host, port = text.rsplit(":", 1)
    try:
        return local(host) and 0 < int(port) <= 65535
    except ValueError:
        return False


def address(ticket):
    if not isinstance(ticket, str) or len(ticket) > 1024:
        raise ValueError("Invalid ticket.")
    addr = iroh.EndpointTicket.from_string(ticket).endpoint_addr()
    direct = addr.direct_addresses()
    if addr.relay_url() or not (1 <= len(direct) <= 8) or not all(_valid_addr(a) for a in direct):
        raise ValueError("Only direct private LAN invitations are supported.")
    return addr


def invitation(value):
    try:
        ticket, token = value.strip().split(".")
        if re.fullmatch("[0-9a-f]{32}", token):
            return str(address(ticket).id()), ticket, token
    except Exception:
        pass
    raise ValueError("Invalid invitation. Ask for a new /invite.")


def _parse_hint(key, hint):
    if not isinstance(hint, str) or not hint:
        return []
    if ":" in hint:
        return [p for p in (x.strip() for x in hint.split(",")) if _valid_addr(p)][:8]
    with suppress(Exception):
        addr = address(hint)
        if str(addr.id()) == key:
            return list(addr.direct_addresses())[:8]
    return []


def _selected_remote_addr(conn, fallback):
    with suppress(Exception):
        paths = conn.paths()
        for prefer_selected in (True, False):
            for path in paths:
                if path.is_ip and (not prefer_selected or path.is_selected) and _valid_addr(path.remote_addr):
                    return path.remote_addr
    return fallback


def _host(addr):
    return addr.rsplit(":", 1)[0].strip("[]").split("%")[0]


async def exchange(conn, payload, limit):
    stream = await conn.open_bi()
    await stream.send().write_all(payload)
    await stream.send().finish()
    return await stream.recv().read_to_end(limit)


async def reply(stream, data):
    sender = stream.send()
    await sender.write_all(data)
    await sender.finish()
    await sender.stopped()


def _clean_text(text, limit):
    if not isinstance(text, str):
        raise ValueError("Expected text.")
    cleaned = _sanitize(text).strip()
    if not cleaned:
        raise ValueError("Empty response.")
    encoded = cleaned.encode("utf-8")
    return encoded[:limit].decode("utf-8", errors="ignore").rstrip() if len(encoded) > limit else cleaned


def _json_reply(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def _verify_ed25519(peer_id, message, sig_bytes):
    iroh.EndpointId.from_string(peer_id).verify(message, iroh.Signature.from_bytes(sig_bytes))
    return True


def _err(code, message):
    return _json_reply({"ok": False, "code": code, "error": message})


class Node:
    def __init__(self, home, name="", notify=lambda message: None, *,
                 ai_handler=None, ai_available=lambda: False, discovery_port=DISCOVERY_PORT,
                 on_event=None, internet=False):
        if version("iroh") != "1.2.0":
            raise RuntimeError("Install iroh==1.2.0 in the Raven environment.")
        self.book = Book(home, name)
        self.notify, self.ai_handler, self.ai_available = notify, ai_handler, ai_available
        self.on_event, self.internet = on_event, internet
        self.discovery_port = discovery_port
        self.endpoint = self.discovery = self.bound_host = self.nonce = None
        self.pairing = PairingManager()
        self.verified_addrs: dict[str, list[str]] = {}
        # Reused friend connections let Iroh finish hole punching; links hold the last observed path.
        self.conns, self.links, self.heard = {}, {}, {}
        self.last_sent_rowid: dict[str, int] = {}
        self.port, self.id, self.rejected, self.expiry = 0, "", 0, 0.0
        self.tasks, self.ai_allowed, self.ai_busy = set(), set(), False
        self.arrivals, self.ai_arrivals, self.seen_requests = deque(maxlen=64), deque(maxlen=6), deque(maxlen=256)

    def _emit_event(self, event):
        if self.on_event is not None:
            self.on_event(event)

    def _is_blocked(self, key):
        return self.book.peers().get(key, ("", "", ""))[2] == "blocked"

    def _save_paired_friend(self, key, peer_name, peer_addr):
        existing = self.book.peers().get(key)
        saved_name = existing[0] if existing and existing[2] == "friend" else clean(peer_name, 48)
        self.book.set(key, saved_name, peer_addr, "friend")
        if not self.internet:  # In internet mode only paths Iroh actually used count as verified.
            self._record_verified_addr(key, peer_addr)
        return saved_name

    def _own_networks(self):
        nets = []
        for item in self.endpoint.addr().direct_addresses() if self.endpoint else ():
            with suppress(ValueError):
                ip = ip_address(_host(item))
                if ip.version == 6 and ip.is_global:
                    nets.append(IPv6Network(f"{ip}/64", strict=False))
        return nets

    def local_ipv4_addrs(self):
        if self.bound_host:
            return [self.bound_host]
        ips = []
        if self.endpoint is not None:
            for item in self.endpoint.addr().direct_addresses():
                if not item.startswith("[") and ":" in item:
                    ip = item.rsplit(":", 1)[0]
                    if local(ip) and not ip.startswith("127.") and ip not in ips:
                        ips.append(ip)
        if not ips:
            with suppress(OSError):
                cand = lan_ip()
                if local(cand) and not cand.startswith("127."):
                    ips.append(cand)
        return ips or ["127.0.0.1"]

    def _is_friend(self, key):
        return self.book.peers().get(key, ("", "", ""))[2] == "friend"

    def _beacon(self, key):
        return bool(self.discovery and self.discovery.candidate_addrs(key))

    def _present(self, key):
        """Evidence that a friend is up: a signed LAN beacon or a recent verified request."""
        return self._beacon(key) or time.monotonic() - self.heard.get(key, -PRESENCE) < PRESENCE

    def path(self, conn):
        """Label the selected path. Direct is claimed only for a selected IP path that has received packets."""
        with suppress(Exception):
            for path in conn.paths():
                if path.is_selected and path.is_relay:
                    return "Relayed Internet", path.rtt_ms
                if path.is_selected and path.is_ip and path.stats.udp_rx_datagrams:
                    lan = same_lan(_host(path.remote_addr), self._own_networks())
                    return "Direct LAN" if lan else "Direct Internet", path.rtt_ms
        return None, None

    def _observe(self, key, conn):
        label, rtt = self.path(conn)
        self.links.setdefault(key, {}).update(path=label or "Connecting", rtt_ms=rtt, at=time.monotonic())

    def link(self, key):
        """Last observed connection to a friend, refreshed from a live connection when there is one."""
        if (conn := self._live(key)) is not None:
            self._observe(key, conn)
        return dict(self.links.get(key, {}))

    def relay(self):
        """The home relay host in internet mode, once connected."""
        url = self.endpoint.addr().relay_url() if self.internet and self.endpoint else None
        return url.split("//", 1)[-1].rstrip("/").rstrip(".") if url else None

    @property
    def ticket(self):
        addrs = [f"{ip}:{self.port}" for ip in self.local_ipv4_addrs()[:4]]
        return str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(self.endpoint.id(), None, addrs)))

    def check_rate(self):
        now = time.monotonic()
        if len(self.arrivals) == self.arrivals.maxlen and now - self.arrivals[0] < 10:
            raise ValueError
        self.arrivals.append(now)

    def _check_ai_rate(self):
        now = time.monotonic()
        if len(self.ai_arrivals) == self.ai_arrivals.maxlen and now - self.ai_arrivals[0] < AI_RATE_WINDOW:
            return False
        self.ai_arrivals.append(now)
        return True

    async def start(self, host=None):
        if host is not None and not local(host):
            raise ValueError("Use /online with this computer's private IPv4 address.")
        bind_host = host or "0.0.0.0"
        iroh.iroh_ffi.uniffi_set_event_loop(asyncio.get_running_loop())
        make_opts = lambda port: iroh.EndpointOptions(
            bind_addr=f"{bind_host}:{port}", secret_key=self.book.key, alpns=[CONTROL],
            preset=iroh.preset_n0() if self.internet else iroh.preset_minimal(),
            relay_mode=iroh.RelayMode.default_mode() if self.internet else iroh.RelayMode.disabled(),
        )
        try:
            endpoint = await iroh.Endpoint.bind(make_opts(self.book.port))
        except (iroh.IrohError, OSError):
            if not self.book.port:
                raise
            endpoint = await iroh.Endpoint.bind(make_opts(0))
        self.endpoint, self.bound_host = endpoint, host
        self.port = next(int(a.rsplit(":", 1)[1]) for a in endpoint.bound_sockets() if not a.startswith("["))
        self.book.set_port(self.port)
        self.id = str(endpoint.id())
        self._spawn(self._accept())
        secret_key = endpoint.secret_key()
        self.discovery = LocalDiscovery(
            self.id, self.book.name, self.port, self.local_ipv4_addrs,
            port=self.discovery_port, loopback_only=(host == "127.0.0.1"),
            known_friends=lambda: [k for k, (_, _, s) in self.book.peers().items() if s == "friend"],
            sign=lambda msg: secret_key.sign(msg).to_bytes(),
            verify=_verify_ed25519,
        )
        await self.discovery.start()
        if self.internet:
            with suppress(TimeoutError):
                async with asyncio.timeout(RELAY_WAIT):
                    await endpoint.online()
        return self.id

    def _spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _accept(self):
        while incoming := await self.endpoint.accept_next():
            try:
                remote = await incoming.remote_addr()
                host = remote.addr.rsplit(":", 1)[0] if isinstance(remote, iroh.IncomingAddr.IP) else ""
                lan = same_lan(host, self._own_networks())
                # Internet mode also admits relayed and public paths: requests are authorized by identity.
                if (lan or self.internet) and len(self.tasks) < 48:
                    self._spawn(self._handle(incoming, host if lan else ""))
                    continue
            except (ValueError, iroh.IrohError):
                pass
            self.rejected += 1
            await incoming.refuse()

    async def _handle(self, incoming, lan_host):
        """Serve a connection. A friend's connection stays open for reuse; anyone else gets one request."""
        conn = None
        try:
            async with asyncio.timeout(TIMEOUT):
                conn = await (await incoming.accept()).connect()
                if conn.alpn() != CONTROL:
                    raise PermissionError
                key = str(conn.remote_id())
                conn.set_max_concurrent_bi_streams(8)
                stream = await conn.accept_bi()
        except Exception:
            self.rejected += 1
            if conn:
                conn.close(0, b"closed")
            return
        try:
            while self._is_friend(key):
                self._spawn(self._serve(key, stream, lan_host))
                stream = await conn.accept_bi()
            await self._serve(key, stream, lan_host)
        except Exception:
            pass  # The friend closed or lost the connection.
        finally:
            conn.close(0, b"closed")

    async def _serve(self, key, stream, lan_host):
        try:
            async with asyncio.timeout(TIMEOUT):
                packet = json.loads((await stream.recv().read_to_end(LIMIT)).decode())
            if type(packet) is not list or not packet:
                raise ValueError
            if packet[0] == "ai_request":
                result = await self._handle_ai_request(key, packet)
            elif packet[0] == "pair_confirm":
                result = await self._handle_pair_confirm(key, packet)
            else:
                result = self._control(key, packet, lan_host)
            async with asyncio.timeout(TIMEOUT):
                await reply(stream, result)
            if self._is_friend(key):
                self.heard[key] = time.monotonic()
        except Exception:
            self.rejected += 1
            with suppress(Exception):
                await stream.send().reset(1)  # Fail this request at once without closing a shared connection.

    def _invited(self, token):
        return (isinstance(token, str) and re.fullmatch("[0-9a-f]{32}", token) is not None and bool(self.nonce)
                and secrets.compare_digest(self.nonce, token) and time.monotonic() <= self.expiry)

    def _control(self, key, packet, lan_host):
        match packet:
            case ["pair_init", str(sid), name, str(commit_hex), int(port), *token] if (
                    type(port) is int and 0 < port <= 65535 and len(token) <= 1):
                if self._is_blocked(key):
                    self.rejected += 1
                    return _err("blocked", "Pairing refused.")
                # Pairing needs this device's one-use invitation, or a requester on the same LAN.
                if token and not self._invited(token[0]):
                    self.rejected += 1
                    return _err("invalid", "Invitation expired or already used. Ask for a new /invite.")
                if not token and not (lan_host or self._beacon(key)):
                    self.rejected += 1
                    return _err("invite_required", "Use /invite and /add to pair across networks.")
                status, session = self.pairing.accept_init(
                    self.id, key, clean(name, 48), f"{lan_host}:{port}" if lan_host else "", sid, commit_hex
                )
                if status != "ok" or session is None:
                    self.rejected += int(status != "tiebreak")
                    return _err(status, "Pairing request refused or rate limited.")
                if token:
                    self.nonce = None
                return _json_reply({"ok": True, "name": self.book.name, "nonce": session.nonce_r.hex()})
            case ["pair_reveal", str(sid), str(nonce_i_hex)]:
                session = self.pairing.accept_reveal(key, sid, nonce_i_hex)
                if session is None:
                    self.rejected += 1
                    return _err("invalid", "Pairing verification failed.")
                msg = f"Pairing request from {session.peer_name}. Enter /online to review."
                self.notify(msg)
                self._emit_event(("system", "info", msg))
                return _json_reply({"ok": True})
            case ["pair_cancel", str(sid)]:
                session = self.pairing.get(sid)
                if session and session.peer_id == key and session.state in ("init", "ready"):
                    session.peer_cancelled = True
                    self.pairing.finish(sid, "cancelled")
                return _json_reply({"ok": True})
            case ["status"]:
                self.book.friend(key)
                return b"online+ai" if key in self.ai_allowed and self.ai_available() else b"online"
            case ["message", text, str(msg_id)] if re.fullmatch("[0-9a-f]{32}", msg_id):
                name, _, _ = self.book.friend(key)
                if msg_id in self.seen_requests:
                    return b"ok"  # A retry after a stale connection; already delivered.
                self.check_rate()
                text = clean(text, 4096)
                rowid = self.book.record(key, False, text)
                self.seen_requests.append(msg_id)
                self.notify(f"Friend {name} (human) [{key[:12]}] > {text}")
                self._emit_event(("message", key, name, text, rowid))
                return b"ok"
            case _:
                raise ValueError

    async def _handle_pair_confirm(self, key, packet):
        match packet:
            case ["pair_confirm", str(sid), str(mac_i)]:
                pass
            case _:
                raise ValueError
        if self._is_blocked(key):
            self.rejected += 1
            return _err("blocked", "Pairing refused.")
        session = self.pairing.get(sid)
        if session is None or session.role != "responder" or session.peer_id != key:
            return _err("expired", "Pairing session expired.")
        if session.state == "rejected" or session.local_decision == "reject":
            return _err("rejected", "Pairing declined.")
        if session.state != "ready" or session.expired():
            return _err("expired", "Pairing session expired.")
        if not verify_confirm_mac(mac_i, session.confirm_key, "initiator", sid, session.initiator_id, session.responder_id):
            self.rejected += 1
            self.pairing.finish(sid, "rejected")
            return _err("invalid", "Pairing verification failed.")
        session.peer_confirmed = True
        session.peer_event.set()
        if session.local_decision is None and (rem := session.remaining()) > 0:
            with suppress(TimeoutError):
                async with asyncio.timeout(rem):
                    await session.local_event.wait()
        if self._is_blocked(key):
            self.pairing.finish(sid, "rejected")
            return _err("blocked", "Pairing refused.")
        if session.local_decision == "reject":
            return _err("rejected", "Pairing declined.")
        if session.local_decision != "approve" or session.peer_cancelled or session.expired():
            self.pairing.finish(sid, "expired")
            return _err("expired", "Pairing timed out or was cancelled.")
        self._save_paired_friend(key, session.peer_name, session.peer_addr)
        mac_r = confirm_mac(session.confirm_key, "responder", sid, session.initiator_id, session.responder_id)
        self.pairing.finish(sid, "complete")
        return _json_reply({"ok": True, "status": "complete", "mac": mac_r, "name": self.book.name})

    async def _handle_ai_request(self, key, packet):
        match packet:
            case ["ai_request", str(req_id), str(kind), int(hop), str(text)]:
                pass
            case _:
                raise ValueError
        name, _, _ = self.book.friend(key)
        if type(hop) is not int or hop not in (0, 1) or kind not in ("human", "raven") or not re.fullmatch(r"[0-9a-f]{16,64}", req_id):
            raise ValueError
        if req_id in self.seen_requests:
            return _err("duplicate", "Duplicate AI request ignored.")
        if key not in self.ai_allowed:
            self.rejected += 1
            return _err("unauthorized", "Remote AI communication is not enabled for you.")
        if not self._check_ai_rate():
            return _err("rate_limited", "Too many AI requests. Try again shortly.")
        if self.ai_busy:
            return _err("busy", "Remote Raven is currently busy. Try again shortly.")
        if self.ai_handler is None or not self.ai_available():
            return _err("unavailable", "Remote Raven has no local model available.")
        text = clean(text, AI_REQUEST_LIMIT)
        self.seen_requests.append(req_id)
        self.ai_busy = True
        try:
            async with asyncio.timeout(AI_TIMEOUT - 5):
                answer = await asyncio.to_thread(self.ai_handler, name, key, kind, text)
        except TimeoutError:
            return _err("timeout", "Remote Raven timed out.")
        except RavenError as error:
            return _err("unavailable", _clean_text(str(error), 200))
        except Exception:
            return _err("error", "Remote Raven could not answer right now.")
        finally:
            self.ai_busy = False
        if answer is None:
            return _err("busy", "Remote Raven is currently busy. Try again shortly.")
        try:
            reply_text = _clean_text(answer, AI_REPLY_LIMIT)
        except ValueError:
            return _err("error", "Remote Raven returned an empty response.")
        who = f"{name}'s Raven (AI)" if kind == "raven" else f"{name} (human)"
        self.notify(f"Your Raven (AI) answered {who} [{key[:12]}] > {reply_text}")
        self._emit_event(("ai_answered", key, name, kind, reply_text))
        return _json_reply({"ok": True, "request_id": req_id, "sender": "raven", "text": reply_text})

    def _candidate_addrs(self, key, extra=()):
        """Private IPv4 hints. Internet mode uses only verified or live ones: a dead hint costs Iroh a second."""
        peer = self.book.peers().get(key)
        live = [self.verified_addrs.get(key, ()), self.discovery.candidate_addrs(key) if self.discovery else ()]
        groups = live if self.internet else [extra, *live, _parse_hint(key, peer[1]) if peer else ()]
        return list(dict.fromkeys(a for g in groups for a in g if _valid_addr(a)))[:6]

    def _record_verified_addr(self, key, addr_str):
        if not _valid_addr(addr_str):
            return
        self.verified_addrs[key] = ([addr_str] + [a for a in self.verified_addrs.get(key, []) if a != addr_str])[:4]
        peer = self.book.peers().get(key)
        if peer and peer[2] == "friend":
            hint = ",".join(self.verified_addrs[key])
            if peer[1] != hint:
                self.book.update_hint(key, hint)

    async def _try_addrs(self, key, eid, cands, protocol, timeout):
        last_err = None
        for addr_str in cands:
            try:
                async with asyncio.timeout(timeout):
                    conn = await self.endpoint.connect(iroh.EndpointAddr(eid, None, [addr_str]), protocol)
                if str(conn.remote_id()) != key or conn.alpn() != protocol:
                    conn.close(1, b"identity mismatch")
                    raise PermissionError("Incorrect peer or protocol.")
                return conn, addr_str
            except Exception as err:
                last_err = err
        raise last_err or ConnectionError("Peer is unreachable on the local network.")

    async def _connect(self, key, protocol, *, addrs=(), allow_rediscover=True):
        if not valid_endpoint_id(key) or key == self.id:
            raise PermissionError("Incorrect endpoint ID.")
        start, cands = time.monotonic(), self._candidate_addrs(key, addrs)
        eid = iroh.EndpointId.from_string(key)
        if self.internet:
            # One attempt: Iroh combines LAN hints, the signed address record, the relay and hole punching.
            async with asyncio.timeout(TIMEOUT):
                conn = await self.endpoint.connect(iroh.EndpointAddr(eid, None, cands), protocol)
            if str(conn.remote_id()) != key or conn.alpn() != protocol:
                conn.close(1, b"identity mismatch")
                raise PermissionError("Incorrect peer or protocol.")
            self._record_verified_addr(key, _selected_remote_addr(conn, None))
            # The path the handshake used: a later direct path means hole punching replaced the relay.
            self.links.setdefault(key, {}).update(connect_ms=(time.monotonic() - start) * 1000, via=self.path(conn)[0])
            return conn
        if not cands and allow_rediscover and self.discovery and self.discovery.active:
            await self.discovery.probe(wait=0.35)
            cands = self._candidate_addrs(key, addrs)
        if not cands:
            raise ConnectionError("Peer is unreachable on the local network.")
        per_addr = 1.0 if (allow_rediscover and self.discovery and self.discovery.active) else min(TIMEOUT, 3.0)
        try:
            conn, winning = await self._try_addrs(key, eid, cands, protocol, per_addr)
        except Exception:
            if not (allow_rediscover and self.discovery and self.discovery.active):
                raise
            await self.discovery.probe(wait=0.35)
            fresh = [a for a in self._candidate_addrs(key, addrs) if a not in cands]
            if not fresh:
                raise
            conn, winning = await self._try_addrs(key, eid, fresh, protocol, 1.5)
        self._record_verified_addr(key, _selected_remote_addr(conn, winning))
        self.links.setdefault(key, {})["connect_ms"] = (time.monotonic() - start) * 1000
        return conn

    def _live(self, key):
        conn = self.conns.get(key)
        if conn is not None and conn.close_reason() is None:
            return conn
        self.conns.pop(key, None)
        return None

    def _drop(self, key, conn):
        if self.conns.get(key) is conn:
            del self.conns[key]
        conn.close(0, b"stale")

    async def _request(self, key, packet, *, addrs=(), limit=64, timeout=TIMEOUT, allow_rediscover=True, reuse=False):
        """One request on its own stream. Friend requests reuse a connection so a direct path can form."""
        payload = _json_reply(packet)
        async with asyncio.timeout(timeout):
            if reuse and (conn := self._live(key)) is not None:
                try:
                    async with asyncio.timeout(QUICK):
                        data = await exchange(conn, payload, limit)
                    self._observe(key, conn)
                    return data
                except Exception as error:
                    if not isinstance(error, TimeoutError) and conn.close_reason() is None:
                        raise  # The friend answered by refusing this request.
                    self._drop(key, conn)  # Stale after a restart or network loss; retries are idempotent.
            conn = await self._connect(key, CONTROL, addrs=addrs, allow_rediscover=allow_rediscover)
            if reuse:
                if (other := self._live(key)) is not None:
                    conn.close(0, b"duplicate")
                    conn = other
                self.conns[key] = conn
            try:
                data = await exchange(conn, payload, limit)
                self._observe(key, conn)
                return data
            finally:
                if not reuse:
                    conn.close(0, b"done")

    async def _json_request(self, key, packet, *, addrs=(), limit=PAIR_FRAME_LIMIT,
                            timeout=TIMEOUT, allow_rediscover=True):
        raw = await self._request(key, packet, addrs=addrs, limit=limit, timeout=timeout, allow_rediscover=allow_rediscover)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as error:
            raise ConnectionError("Invalid response from peer.") from error
        if not isinstance(data, dict):
            raise ConnectionError("Invalid response from peer.")
        return data

    async def discover(self, wait=0.45):
        if self.discovery is None:
            return []
        if self.discovery.active:
            await self.discovery.probe(wait=wait)
        return self.discovery.snapshot()

    def discovery_status(self):
        return (self.discovery.active, self.discovery.last_error) if self.discovery else (False, "Discovery not initialized.")

    async def talk_directory(self, wait=0.45):
        nearby_raw = await self.discover(wait=wait)
        peers = self.book.peers()
        incoming = [s for s in self.pairing.incoming_ready() if not self._is_blocked(s.peer_id)]
        friend_rows = [(k, name) for k, (name, _, st) in peers.items() if st == "friend"]
        legacy_pending = [(k, name) for k, (name, _, st) in peers.items() if st == "pending"]
        blocked_ids = {k for k, (_, _, st) in peers.items() if st == "blocked"}
        friend_keys = [k for k, _ in friend_rows]
        statuses = dict(zip(friend_keys, await asyncio.gather(*(self.status(k, allow_rediscover=False) for k in friend_keys))))
        friends = sorted(
            [(k, name, statuses.get(k, "offline or unapproved"), self.ai_enabled(k)) for k, name in friend_rows],
            key=lambda r: (r[2] not in ("online", "online+ai"), r[1].casefold(), r[0]),
        )
        links = {k: self.link(k) for k in friend_keys}
        known = set(friend_keys) | blocked_ids | {s.peer_id for s in incoming} | {k for k, _ in legacy_pending} | {self.id}
        active, err = self.discovery_status()
        return {
            "requests": incoming, "legacy_pending": legacy_pending, "friends": friends,
            "nearby": [(p.peer_id, p.name) for p in nearby_raw if p.peer_id not in known],
            "discovery_active": active, "discovery_error": err,
            "links": links, "internet": self.internet, "relay": self.relay(),
        }

    async def start_pair(self, peer_id, peer_name="", *, token=None, addrs=()):
        """Begin SAS pairing with a nearby device, or with the device whose invitation carries token."""
        if peer_id == self.id or not valid_endpoint_id(peer_id):
            raise ValueError("Invalid peer.")
        if self._is_blocked(peer_id):
            raise PermissionError("Contact is blocked. Unblock them in /friends first.")
        if incoming := self.pairing.incoming_for(peer_id):
            return incoming
        cands = self._candidate_addrs(peer_id, addrs)
        if not cands and not self.internet and self.discovery and self.discovery.active:
            await self.discovery.probe(wait=0.35)
            cands = self._candidate_addrs(peer_id, addrs)
        if not cands and not self.internet:
            raise ConnectionError("Device is no longer reachable. Try /online again.")
        session = self.pairing.begin_outgoing(self.id, peer_id, peer_name or peer_id[:12], cands[0] if cands else "")
        try:
            resp = await self._json_request(
                peer_id, ["pair_init", session.session_id, self.book.name, session.commit_hex, self.port,
                          *([token] if token else [])],
                addrs=cands, allow_rediscover=False,
            )
            if not resp.get("ok"):
                self.pairing.finish(session.session_id, "cancelled")
                if resp.get("code") == "tiebreak":
                    if winner := await self.pairing.wait_incoming_for(peer_id, timeout=3.0):
                        return winner
                    raise ConnectionError("Simultaneous pairing collision. Try /online again.")
                if resp.get("code") == "blocked":
                    raise PermissionError("Pairing refused by remote device.")
                raise RavenError(_clean_text(str(resp.get("error") or "Pairing refused."), 160))
            self.pairing.complete_outgoing_challenge(session, clean(resp.get("name"), 48), str(resp.get("nonce") or ""))
            reveal = await self._json_request(
                peer_id, ["pair_reveal", session.session_id, session.nonce_i.hex()], addrs=cands, allow_rediscover=False,
            )
            if not reveal.get("ok"):
                self.pairing.finish(session.session_id, "rejected")
                raise PermissionError("Pairing verification failed.")
            return session
        except Exception:
            if session.state == "init":
                self.pairing.finish(session.session_id, "cancelled")
            raise

    async def _send_pair_cancel(self, peer_id, session_id, addrs=()):
        with suppress(Exception):
            await self._request(peer_id, ["pair_cancel", session_id], addrs=addrs, limit=256, timeout=2.0, allow_rediscover=False)

    async def confirm_pair(self, session_id, approved):
        session = self.pairing.get(session_id)
        if session is None or session.expired():
            raise TimeoutError("Pairing code expired. Try /online again.")
        if session.state == "cancelled" or session.peer_cancelled:
            return "cancelled", session.peer_id, session.peer_name
        if session.state == "rejected":
            return "rejected", session.peer_id, session.peer_name
        if session.state != "ready":
            raise TimeoutError("Pairing code expired. Try /online again.")
        if not approved:
            if session.role == "responder":
                session.local_decision = "reject"
            self.pairing.finish(session_id, "rejected" if session.role == "responder" else "cancelled")
            await self._send_pair_cancel(session.peer_id, session_id, [session.peer_addr])
            return "cancelled", session.peer_id, session.peer_name
        return await (self._confirm_initiator(session) if session.role == "initiator" else self._confirm_responder(session))

    async def _confirm_initiator(self, session):
        sid = session.session_id
        mac_i = confirm_mac(session.confirm_key, "initiator", sid, session.initiator_id, session.responder_id)
        try:
            resp = await self._json_request(
                session.peer_id, ["pair_confirm", sid, mac_i], addrs=[session.peer_addr],
                timeout=max(5.0, session.remaining() + 2.0), allow_rediscover=False,
            )
        except asyncio.CancelledError:
            self.pairing.finish(sid, "cancelled")
            self._spawn(self._send_pair_cancel(session.peer_id, sid, [session.peer_addr]))
            raise
        if not resp.get("ok"):
            code = resp.get("code")
            self.pairing.finish(sid, "rejected" if code == "rejected" else "expired")
            if code == "rejected":
                return "rejected", session.peer_id, session.peer_name
            if code == "expired":
                raise TimeoutError("Pairing code expired. Try /online again.")
            raise PermissionError(_clean_text(str(resp.get("error") or "Pairing refused."), 160))
        if resp.get("status") != "complete" or not verify_confirm_mac(
            str(resp.get("mac") or ""), session.confirm_key, "responder", sid, session.initiator_id, session.responder_id
        ):
            self.pairing.finish(sid, "rejected")
            raise PermissionError("Pairing confirmation check failed.")
        saved_name = self._save_paired_friend(session.peer_id, resp.get("name") or session.peer_name, session.peer_addr)
        self.pairing.finish(sid, "complete")
        return "connected", session.peer_id, saved_name

    async def _confirm_responder(self, session):
        sid = session.session_id
        session.local_decision = "approve"
        session.local_event.set()
        try:
            if session.state != "complete":
                if (rem := session.remaining()) <= 0:
                    raise TimeoutError("Pairing code expired. Try /online again.")
                async with asyncio.timeout(max(0.1, rem)):
                    await session.done_event.wait()
        except asyncio.CancelledError:
            session.local_decision = "reject"
            self.pairing.finish(sid, "cancelled")
            self._spawn(self._send_pair_cancel(session.peer_id, sid, [session.peer_addr]))
            raise
        except TimeoutError as error:
            self.pairing.finish(sid, "expired")
            raise TimeoutError("Pairing timed out waiting for the other device.") from error
        if session.state == "complete":
            existing = self.book.peers().get(session.peer_id)
            return "connected", session.peer_id, existing[0] if existing else session.peer_name
        if session.peer_cancelled or session.state == "cancelled":
            return "cancelled", session.peer_id, session.peer_name
        raise TimeoutError("Pairing code expired. Try /talk again.")

    def invite(self):
        self.nonce = secrets.token_hex(16)
        self.expiry = time.monotonic() + 300
        return self.ticket + "." + self.nonce

    async def add(self, value):
        """Start SAS pairing with the device that created this one-use invitation."""
        key, ticket, token = invitation(value)
        return await self.start_pair(key, token=token, addrs=address(ticket).direct_addresses())

    def approve(self, key):
        name, ticket, state = self.book.peers()[key]
        if state != "pending":
            raise PermissionError("No pending invitation.")
        self.book.set(key, name, ticket, "friend")

    def allow_ai(self, key, enabled):
        self.book.friend(key)
        (self.ai_allowed.add if enabled else self.ai_allowed.discard)(key)
        return key in self.ai_allowed

    def ai_enabled(self, key):
        return key in self.ai_allowed

    async def remove(self, key, block=False, name=""):
        self.ai_allowed.discard(key)
        self.verified_addrs.pop(key, None)
        self.links.pop(key, None)
        self.heard.pop(key, None)
        if (conn := self.conns.get(key)) is not None:
            self._drop(key, conn)
        for session in list(self.pairing.sessions.values()):
            if session.peer_id == key and session.state in ("init", "ready"):
                name = name or session.peer_name
                session.local_decision = "reject"
                self.pairing.finish(session.session_id, "rejected" if block else "cancelled")
        self.book.remove(key, block, name=name)

    async def status(self, key, *, allow_rediscover=True):
        self.book.friend(key)
        with suppress(Exception):
            async with asyncio.timeout(5 if self.internet else 3):
                result = await self._request(key, ["status"], allow_rediscover=allow_rediscover, reuse=True)
            if result in (b"online", b"online+ai"):
                return result.decode()
        self.links[key] = {"path": "Unreachable" if self._present(key) else "Offline", "at": time.monotonic()}
        return "offline or unapproved"

    async def send(self, key, text):
        self.book.friend(key)
        text = clean(text, 4096)
        start = time.monotonic()
        if await self._request(key, ["message", text, secrets.token_hex(16)], reuse=True) != b"ok":
            raise ConnectionError("Delivery unconfirmed.")
        self.last_sent_rowid[key] = self.book.record(key, True, text)
        return (time.monotonic() - start) * 1000

    async def ask_ai(self, key, text, *, sender_kind="human", hop=0):
        self.book.friend(key)
        if sender_kind not in ("human", "raven") or type(hop) is not int or hop not in (0, 1):
            raise ValueError("Invalid AI request parameters.")
        text, request_id, start = clean(text, AI_REQUEST_LIMIT), secrets.token_hex(16), time.monotonic()
        resp = await self._json_request(
            key, ["ai_request", request_id, sender_kind, hop, text], limit=AI_FRAME_LIMIT, timeout=AI_TIMEOUT,
        )
        if not resp.get("ok"):
            msg = _clean_text(str(resp.get("error") or "Remote AI request refused."), 200)
            if resp.get("code") == "unauthorized":
                raise PermissionError(msg)
            raise RavenError(msg)
        if resp.get("request_id") != request_id or resp.get("sender") != "raven":
            raise ConnectionError("Mismatched response from remote Raven.")
        return _clean_text(str(resp.get("text") or ""), AI_REPLY_LIMIT), (time.monotonic() - start) * 1000

    async def close(self):
        self.ai_allowed.clear()
        self.pairing.cancel_all()
        if self.discovery is not None:
            await self.discovery.stop()
            self.discovery = None
        self.conns.clear()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.endpoint:
            await self.endpoint.close()
        self.endpoint = None
        self.book.db.close()
