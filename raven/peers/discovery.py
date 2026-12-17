"""Zero-dependency local LAN discovery over IPv4 UDP multicast and broadcast.

Discovery advertisements are untrusted connection hints only — never proof of
identity. Cryptographic identity is always verified over Iroh QUIC.
"""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network, IPv6Network, ip_address
import json
import re
import socket
import time

from raven.owner.store import clean

DISCOVERY_GROUP = "239.255.77.82"
DISCOVERY_PORT = 45829
PACKET_LIMIT = 512
PEER_TTL = 15.0
BEACON_INTERVAL = 4.0
PROBE_REPLY_MIN_INTERVAL = 0.4
MAX_PEERS = 64
MAX_ADDRS_PER_PEER = 4
MAX_PEERS_PER_IP = 8
INCOMING_RATE_WINDOW = 5.0
INCOMING_RATE_MAX = 60

LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")))
_ULA = IPv6Network("fc00::/7")
_ENDPOINT_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_SIG_HEX_RE = re.compile(r"^[0-9a-f]{128}$")


def discovery_sign_bytes(kind: str, peer_id: str, src_ip: str, port: int, ts_ms: int, name: str) -> bytes:
    return (
        b"raven-lan-v1\x00" + kind.encode("ascii") + b"\x00"
        + bytes.fromhex(peer_id) + socket.inet_aton(src_ip)
        + port.to_bytes(2, "big") + ts_ms.to_bytes(8, "big") + name.encode("utf-8")
    )


def local_ipv4(host: str) -> bool:
    try:
        addr = IPv4Address(host)
    except ValueError:
        return False
    return any(addr in net for net in LAN)


def same_lan(host: str, own=()) -> bool:
    """Private IPv4, or IPv6 that is loopback, link-local, unique-local or inside one of our /64 networks.

    Iroh binds IPv6 too and may reuse a peer's global IPv6 address on the same link, even in LAN mode.
    """
    try:
        ip = ip_address(host.strip("[]").split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.version == 4:
        return local_ipv4(str(ip))
    return ip.is_loopback or ip.is_link_local or ip in _ULA or any(ip in net for net in own)


def valid_endpoint_id(value: str) -> bool:
    return isinstance(value, str) and bool(_ENDPOINT_ID_RE.fullmatch(value))


@dataclass
class DiscoveredPeer:
    peer_id: str
    name: str
    addrs: dict[str, float] = field(default_factory=dict)  # "ip:port" -> last_seen
    last_seen: float = 0.0

    def ordered_addrs(self) -> list[str]:
        return [a for a, _ in sorted(self.addrs.items(), key=lambda kv: kv[1], reverse=True)]


class _DatagramBridge(asyncio.DatagramProtocol):
    def __init__(self, owner: LocalDiscovery):
        self.owner = owner

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.owner._on_datagram(data, addr)

    def error_received(self, exc: Exception) -> None:
        self.owner.last_error = str(exc) or type(exc).__name__


class LocalDiscovery:
    """Lightweight LAN discovery using stdlib UDP multicast + broadcast."""

    def __init__(self, local_id: str, local_name: str, iroh_port: int, get_interfaces, *,
                 port: int = DISCOVERY_PORT, group: str = DISCOVERY_GROUP,
                 loopback_only: bool = False, known_friends=lambda: (), sign=None, verify=None):
        self.local_id, self.local_name, self.iroh_port = local_id, local_name, iroh_port
        self.get_interfaces, self.port, self.group = get_interfaces, port, group
        self.loopback_only, self.known_friends = loopback_only, known_friends
        self.sign, self.verify = sign, verify
        self.peers: dict[str, DiscoveredPeer] = {}
        self._max_ts: dict[str, int] = {}
        self.transport: asyncio.DatagramTransport | None = None
        self._recv_sock: socket.socket | None = None
        self._send_socks: dict[str, socket.socket] = {}
        self._joined_ifaces: set[str] = set()
        self._beacon_task: asyncio.Task | None = None
        self._arrivals: deque[float] = deque(maxlen=INCOMING_RATE_MAX)
        self._last_probe_reply = 0.0
        self._last_tx_ts = 0
        self.active = False
        self.last_error: str | None = None
        self.tx_packets = self.tx_bytes = self.rx_packets = self.rx_bytes = self.dropped_packets = 0

    def _next_ts(self) -> int:
        ts = max(int(time.time() * 1000), self._last_tx_ts + 1)
        self._last_tx_ts = ts
        return ts

    def _build_packet(self, kind: str, src_ip: str, ts_ms: int) -> bytes:
        body = {
            "r": "raven-lan", "v": 1, "t": kind, "id": self.local_id,
            "n": self.local_name, "p": self.iroh_port, "ts": ts_ms,
        }
        if self.sign is not None:
            sig = self.sign(discovery_sign_bytes(kind, self.local_id, src_ip, self.iroh_port, ts_ms, self.local_name))
            body["s"] = sig.hex()
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > PACKET_LIMIT:
            raise ValueError("Discovery advertisement exceeds packet limit.")
        return payload

    def _current_interfaces(self) -> list[str]:
        if self.loopback_only:
            return ["127.0.0.1"]
        seen = list(dict.fromkeys(ip for ip in self.get_interfaces() if local_ipv4(ip) and not ip.startswith("127.")))
        return seen or ["127.0.0.1"]

    def _sync_interfaces(self) -> list[str]:
        ifaces = self._current_interfaces()
        if self._recv_sock is None:
            return ifaces
        desired = set(ifaces)
        for stale in list(self._joined_ifaces - desired):
            with suppress(OSError):
                self._recv_sock.setsockopt(
                    socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP,
                    socket.inet_aton(self.group) + socket.inet_aton(stale),
                )
            self._joined_ifaces.discard(stale)
            if sock := self._send_socks.pop(stale, None):
                with suppress(OSError):
                    sock.close()
        for ip in ifaces:
            if ip not in self._joined_ifaces:
                try:
                    self._recv_sock.setsockopt(
                        socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(self.group) + socket.inet_aton(ip),
                    )
                    self._joined_ifaces.add(ip)
                except OSError as error:
                    self.last_error = str(error)
        return ifaces

    def _send_socket(self, ip: str) -> socket.socket | None:
        if sock := self._send_socks.get(ip):
            return sock
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            sock.bind((ip, 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            sock.setblocking(False)
            self._send_socks[ip] = sock
            return sock
        except OSError as error:
            self.last_error = str(error)
            return None

    async def start(self) -> bool:
        if self.port <= 0:
            self.active, self.last_error = False, "Local discovery disabled."
            return False
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                with suppress(OSError):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            with suppress(OSError):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.port))
            sock.setblocking(False)
            self._recv_sock = sock
            self._sync_interfaces()
            self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: _DatagramBridge(self), sock=sock,
            )
            self.active = True
            self.send("p")
            self._beacon_task = asyncio.create_task(self._beacon_loop())
            return True
        except OSError as error:
            self.active, self.last_error = False, str(error)
            if self._recv_sock is not None:
                with suppress(OSError):
                    self._recv_sock.close()
                self._recv_sock = None
            return False

    async def _beacon_loop(self) -> None:
        while self.active:
            await asyncio.sleep(BEACON_INTERVAL)
            self.prune()
            self.send("a")

    def send(self, kind: str) -> bool:
        if not self.active or self.port <= 0:
            return False
        ts_ms = self._next_ts()
        sent_any, last_err = False, None
        for ip in self._sync_interfaces():
            sock = self._send_socket(ip)
            if sock is None:
                continue
            packet = self._build_packet(kind, ip, ts_ms)
            targets = [(self.group, self.port)]
            if not self.loopback_only and not ip.startswith("127."):
                targets.append(("255.255.255.255", self.port))
            for target in targets:
                try:
                    sock.sendto(packet, target)
                    self.tx_packets += 1
                    self.tx_bytes += len(packet)
                    sent_any = True
                except OSError as error:
                    last_err = str(error)
        self.last_error = None if sent_any else (last_err or self.last_error)
        return sent_any

    async def probe(self, wait: float = 0.45) -> None:
        if not self.active:
            return
        self.prune()
        self.send("p")
        if wait > 0:
            await asyncio.sleep(wait)
            self.prune()

    def _on_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        now, sender_ip = time.monotonic(), addr[0]
        self.rx_packets += 1
        self.rx_bytes += len(data)
        if (not data or len(data) > PACKET_LIMIT or not local_ipv4(sender_ip)
                or (self.loopback_only and sender_ip != "127.0.0.1")):
            self.dropped_packets += 1
            return
        if len(self._arrivals) == self._arrivals.maxlen and now - self._arrivals[0] < INCOMING_RATE_WINDOW:
            self.dropped_packets += 1
            return
        self._arrivals.append(now)
        try:
            packet = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.dropped_packets += 1
            return
        if not isinstance(packet, dict) or packet.get("r") != "raven-lan" or packet.get("v") != 1:
            self.dropped_packets += 1
            return
        kind, peer_id, port = packet.get("t"), packet.get("id"), packet.get("p")
        ts_ms = packet.get("ts", 0)
        if (kind not in ("a", "p", "b") or not valid_endpoint_id(peer_id)
                or type(port) is not int or not (0 < port <= 65535)
                or type(ts_ms) is not int or not (0 <= ts_ms < (1 << 63))):
            self.dropped_packets += 1
            return
        if peer_id == self.local_id:
            return
        try:
            name = clean(packet.get("n"), 48)
        except ValueError:
            self.dropped_packets += 1
            return
        if self.verify is not None:
            sig_hex = packet.get("s")
            if not isinstance(sig_hex, str) or not _SIG_HEX_RE.fullmatch(sig_hex):
                self.dropped_packets += 1
                return
            try:
                if not self.verify(
                    peer_id, discovery_sign_bytes(kind, peer_id, sender_ip, port, ts_ms, name), bytes.fromhex(sig_hex)
                ):
                    self.dropped_packets += 1
                    return
            except Exception:
                self.dropped_packets += 1
                return
        prev_ts = self._max_ts.get(peer_id, 0)
        if ts_ms and prev_ts and ts_ms < prev_ts:
            self.dropped_packets += 1
            return
        if ts_ms > prev_ts:
            self._max_ts[peer_id] = ts_ms
        candidate = f"{sender_ip}:{port}"
        if kind == "b":
            if entry := self.peers.get(peer_id):
                entry.addrs.pop(candidate, None)
                if not entry.addrs:
                    self.peers.pop(peer_id, None)
            return

        self.prune(now)
        entry = self.peers.get(peer_id)
        if entry is None:
            if sum(1 for o in self.peers.values() if any(a.rsplit(":", 1)[0] == sender_ip for a in o.addrs)) >= MAX_PEERS_PER_IP:
                self.dropped_packets += 1
                return
            if len(self.peers) >= MAX_PEERS:
                friends = set(self.known_friends())
                evictable = sorted((p.last_seen, pid) for pid, p in self.peers.items() if pid not in friends)
                if not evictable:
                    self.dropped_packets += 1
                    return
                self.peers.pop(evictable[0][1], None)
            entry = self.peers[peer_id] = DiscoveredPeer(peer_id=peer_id, name=name, last_seen=now)
        if ts_ms > prev_ts:
            for old in [a for a in entry.addrs if a.rsplit(":", 1)[0] == sender_ip and a != candidate]:
                entry.addrs.pop(old, None)
        entry.name, entry.last_seen = name, now
        entry.addrs[candidate] = now
        if len(entry.addrs) > MAX_ADDRS_PER_PEER:
            entry.addrs.pop(min(entry.addrs, key=entry.addrs.get), None)
        if kind == "p" and now - self._last_probe_reply >= PROBE_REPLY_MIN_INTERVAL:
            self._last_probe_reply = now
            self.send("a")

    def prune(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        for peer_id in list(self.peers):
            entry = self.peers[peer_id]
            for cand in [a for a, ts in entry.addrs.items() if now - ts > PEER_TTL]:
                entry.addrs.pop(cand, None)
            if not entry.addrs or now - entry.last_seen > PEER_TTL:
                self.peers.pop(peer_id, None)

    def snapshot(self) -> list[DiscoveredPeer]:
        self.prune()
        return sorted(self.peers.values(), key=lambda p: (p.name.casefold(), p.peer_id))

    def candidate_addrs(self, peer_id: str) -> list[str]:
        self.prune()
        entry = self.peers.get(peer_id)
        return entry.ordered_addrs() if entry else []

    async def stop(self) -> None:
        if self.active:
            with suppress(Exception):
                self.send("b")
        self.active = False
        if self._beacon_task is not None:
            self._beacon_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._beacon_task
            self._beacon_task = None
        if self.transport is not None:
            self.transport.close()
            self.transport = self._recv_sock = None
        elif self._recv_sock is not None:
            with suppress(OSError):
                self._recv_sock.close()
            self._recv_sock = None
        for sock in self._send_socks.values():
            with suppress(OSError):
                sock.close()
        self._send_socks.clear()
        self._joined_ifaces.clear()
        self.peers.clear()
