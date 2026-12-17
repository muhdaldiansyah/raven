"""Commit-then-reveal Short Authentication String (SAS) pairing protocol.

Implements Vaudenay's 3-message commit-then-reveal SAS construction (CRYPTO 2005;
Bluetooth SSP Numeric Comparison / RFC 6189 ZRTP model) with RFC 5869 HKDF-SHA256
and HMAC-SHA256 confirmation tags over Iroh's Ed25519-authenticated QUIC transport.
"""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import hashlib
import hmac
import re
import secrets
import time

from .discovery import valid_endpoint_id

PAIR_TTL = 120.0
MAX_PENDING_SESSIONS = 3
PEER_ATTEMPT_LIMIT = 5
GLOBAL_ATTEMPT_LIMIT = 12
ATTEMPT_WINDOW = 300.0
SEEN_SESSIONS_MAX = 256

_SESSION_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def valid_session_id(value: str) -> bool:
    return isinstance(value, str) and bool(_SESSION_ID_RE.fullmatch(value))


def valid_hex64(value: str) -> bool:
    return isinstance(value, str) and bool(_HEX64_RE.fullmatch(value))


def _id_bytes(endpoint_id: str) -> bytes:
    if not valid_endpoint_id(endpoint_id):
        raise ValueError("Invalid endpoint ID.")
    return bytes.fromhex(endpoint_id)


def hkdf_sha256(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    """RFC 5869 HKDF with SHA-256."""
    if length <= 0 or length > 255 * 32:
        raise ValueError("Invalid HKDF output length.")
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    out, block, counter = bytearray(), b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def make_commitment(initiator_id: str, responder_id: str, nonce_i: bytes) -> str:
    if len(nonce_i) != 32:
        raise ValueError("Invalid initiator nonce.")
    return hashlib.sha256(
        b"raven-pair-commit-v1\x00" + _id_bytes(initiator_id) + _id_bytes(responder_id) + nonce_i
    ).hexdigest()


def verify_commitment(commit_hex: str, initiator_id: str, responder_id: str, nonce_i: bytes) -> bool:
    return valid_hex64(commit_hex) and len(nonce_i) == 32 and secrets.compare_digest(
        make_commitment(initiator_id, responder_id, nonce_i), commit_hex
    )


def derive_sas_and_key(session_id: str, initiator_id: str, responder_id: str,
                       nonce_i: bytes, nonce_r: bytes) -> tuple[str, bytes]:
    if not valid_session_id(session_id) or len(nonce_i) != 32 or len(nonce_r) != 32:
        raise ValueError("Invalid SAS inputs.")
    id_i, id_r = _id_bytes(initiator_id), _id_bytes(responder_id)
    salt = hashlib.sha256(b"raven-pair-sas-v1\x00" + id_i + id_r).digest()
    info = b"raven-sas-6digit\x00" + session_id.encode("ascii") + id_i + id_r
    okm = hkdf_sha256(salt, nonce_i + nonce_r, info, 40)
    code_num = int.from_bytes(okm[:8], "big") % 1_000_000
    return f"{code_num // 1000:03d} {code_num % 1000:03d}", okm[8:40]


def confirm_mac(confirm_key: bytes, role: str, session_id: str,
                initiator_id: str, responder_id: str) -> str:
    if len(confirm_key) != 32 or role not in ("initiator", "responder") or not valid_session_id(session_id):
        raise ValueError("Invalid confirmation MAC parameters.")
    msg = (b"raven-pair-confirm-v1\x00" + role.encode("ascii") + b"\x00"
           + session_id.encode("ascii") + _id_bytes(initiator_id) + _id_bytes(responder_id))
    return hmac.new(confirm_key, msg, hashlib.sha256).hexdigest()


def verify_confirm_mac(actual_hex: str, confirm_key: bytes, role: str, session_id: str,
                       initiator_id: str, responder_id: str) -> bool:
    return valid_hex64(actual_hex) and secrets.compare_digest(
        confirm_mac(confirm_key, role, session_id, initiator_id, responder_id), actual_hex
    )


@dataclass
class PairSession:
    session_id: str
    role: str  # "initiator" or "responder"
    peer_id: str
    peer_name: str
    peer_addr: str
    initiator_id: str
    responder_id: str
    commit_hex: str
    nonce_i: bytes | None = None
    nonce_r: bytes | None = None
    sas: str = ""
    confirm_key: bytes = b""
    state: str = "init"  # init -> ready -> complete | rejected | cancelled | expired
    created_at: float = 0.0
    expires_at: float = 0.0
    local_decision: str | None = None  # "approve" | "reject" | None
    peer_confirmed: bool = False
    peer_cancelled: bool = False
    local_event: asyncio.Event = field(default_factory=asyncio.Event)
    peer_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)

    def remaining(self, now: float | None = None) -> float:
        return max(0.0, self.expires_at - (time.monotonic() if now is None else now))

    def expired(self, now: float | None = None) -> bool:
        return self.remaining(now) <= 0.0

    def wake(self) -> None:
        self.local_event.set()
        self.peer_event.set()
        self.done_event.set()


class PairingManager:
    """Bounded, replay-protected state machine for SAS pairing sessions."""

    def __init__(self, *, ttl: float = PAIR_TTL):
        self.ttl = ttl
        self.sessions: dict[str, PairSession] = {}
        self.seen_sessions: deque[str] = deque(maxlen=SEEN_SESSIONS_MAX)
        self._peer_attempts: dict[str, deque[float]] = {}
        self._global_attempts: deque[float] = deque(maxlen=GLOBAL_ATTEMPT_LIMIT)
        self._incoming_ready_event = asyncio.Event()

    def prune(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        for sid, session in list(self.sessions.items()):
            if session.state in ("complete", "rejected", "cancelled", "expired") and now - session.created_at > self.ttl:
                self.sessions.pop(sid, None)
            elif session.state in ("init", "ready") and session.expired(now):
                session.state = "expired"
                session.wake()
                self.sessions.pop(sid, None)
        cutoff = now - ATTEMPT_WINDOW
        while self._global_attempts and self._global_attempts[0] < cutoff:
            self._global_attempts.popleft()
        for peer_id in list(self._peer_attempts):
            bucket = self._peer_attempts[peer_id]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if not bucket:
                self._peer_attempts.pop(peer_id, None)

    def _record_attempt(self, peer_id: str, now: float) -> bool:
        self.prune(now)
        if len(self._global_attempts) >= GLOBAL_ATTEMPT_LIMIT:
            return False
        bucket = self._peer_attempts.setdefault(peer_id, deque(maxlen=PEER_ATTEMPT_LIMIT))
        if len(bucket) >= PEER_ATTEMPT_LIMIT:
            return False
        self._global_attempts.append(now)
        bucket.append(now)
        return True

    def _drop_existing(self, role: str, peer_id: str) -> None:
        for existing in list(self.sessions.values()):
            if existing.role == role and existing.peer_id == peer_id and existing.state in ("init", "ready"):
                existing.state = "cancelled"
                existing.wake()
                self.sessions.pop(existing.session_id, None)

    def active_sessions(self) -> list[PairSession]:
        self.prune()
        return [s for s in self.sessions.values() if s.state in ("init", "ready")]

    def incoming_ready(self) -> list[PairSession]:
        self.prune()
        return sorted(
            (s for s in self.sessions.values() if s.role == "responder" and s.state == "ready"),
            key=lambda s: s.created_at,
        )

    def incoming_for(self, peer_id: str) -> PairSession | None:
        self.prune()
        return next((s for s in self.sessions.values()
                     if s.role == "responder" and s.peer_id == peer_id and s.state == "ready"), None)

    def outgoing_for(self, peer_id: str) -> PairSession | None:
        self.prune()
        return next((s for s in self.sessions.values()
                     if s.role == "initiator" and s.peer_id == peer_id and s.state in ("init", "ready")), None)

    def get(self, session_id: str) -> PairSession | None:
        self.prune()
        return self.sessions.get(session_id)

    def begin_outgoing(self, local_id: str, peer_id: str, peer_name: str, peer_addr: str) -> PairSession:
        now = time.monotonic()
        self.prune(now)
        if local_id == peer_id:
            raise ValueError("Cannot pair with this device.")
        self._drop_existing("initiator", peer_id)
        if len(self.active_sessions()) >= MAX_PENDING_SESSIONS:
            raise RuntimeError("Too many active pairing requests. Finish or cancel one first.")
        session_id, nonce_i = secrets.token_hex(16), secrets.token_bytes(32)
        session = PairSession(
            session_id=session_id, role="initiator", peer_id=peer_id, peer_name=peer_name,
            peer_addr=peer_addr, initiator_id=local_id, responder_id=peer_id,
            commit_hex=make_commitment(local_id, peer_id, nonce_i), nonce_i=nonce_i,
            created_at=now, expires_at=now + self.ttl,
        )
        self.seen_sessions.append(session_id)
        self.sessions[session_id] = session
        return session

    def complete_outgoing_challenge(self, session: PairSession, peer_name: str, nonce_r_hex: str) -> PairSession:
        self.prune()
        if session.state != "init" or session.expired():
            raise TimeoutError("Pairing session expired.")
        if not valid_hex64(nonce_r_hex):
            raise ValueError("Invalid pairing challenge.")
        nonce_r = bytes.fromhex(nonce_r_hex)
        sas, key = derive_sas_and_key(session.session_id, session.initiator_id, session.responder_id, session.nonce_i, nonce_r)
        session.peer_name, session.nonce_r, session.sas, session.confirm_key, session.state = peer_name, nonce_r, sas, key, "ready"
        return session

    def accept_init(self, local_id: str, peer_id: str, peer_name: str, peer_addr: str,
                    session_id: str, commit_hex: str) -> tuple[str, PairSession | None]:
        now = time.monotonic()
        self.prune(now)
        if peer_id == local_id or not valid_session_id(session_id) or not valid_hex64(commit_hex):
            return "invalid", None
        if session_id in self.seen_sessions or session_id in self.sessions:
            return "replay", None
        if self.outgoing_for(peer_id) is not None:
            if local_id < peer_id:
                return "tiebreak", None
            self._drop_existing("initiator", peer_id)
        if not self._record_attempt(peer_id, now):
            return "rate_limited", None
        self._drop_existing("responder", peer_id)
        if len(self.active_sessions()) >= MAX_PENDING_SESSIONS:
            return "busy", None
        session = PairSession(
            session_id=session_id, role="responder", peer_id=peer_id, peer_name=peer_name,
            peer_addr=peer_addr, initiator_id=peer_id, responder_id=local_id,
            commit_hex=commit_hex, nonce_r=secrets.token_bytes(32),
            created_at=now, expires_at=now + self.ttl,
        )
        self.seen_sessions.append(session_id)
        self.sessions[session_id] = session
        return "ok", session

    def accept_reveal(self, peer_id: str, session_id: str, nonce_i_hex: str) -> PairSession | None:
        self.prune()
        session = self.sessions.get(session_id)
        if (session is None or session.role != "responder" or session.peer_id != peer_id
                or session.state != "init" or session.expired() or not valid_hex64(nonce_i_hex)):
            return None
        nonce_i = bytes.fromhex(nonce_i_hex)
        if not verify_commitment(session.commit_hex, session.initiator_id, session.responder_id, nonce_i):
            session.state = "rejected"
            session.wake()
            self.sessions.pop(session_id, None)
            return None
        sas, key = derive_sas_and_key(session.session_id, session.initiator_id, session.responder_id, nonce_i, session.nonce_r)
        session.nonce_i, session.sas, session.confirm_key, session.state = nonce_i, sas, key, "ready"
        self._incoming_ready_event.set()
        self._incoming_ready_event.clear()
        return session

    async def wait_incoming_for(self, peer_id: str, timeout: float = 3.0) -> PairSession | None:
        deadline = time.monotonic() + timeout
        while True:
            if session := self.incoming_for(peer_id):
                return session
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            try:
                await asyncio.wait_for(self._incoming_ready_event.wait(), min(rem, 0.25))
            except TimeoutError:
                continue

    def finish(self, session_id: str, state: str) -> None:
        if session := self.sessions.get(session_id):
            session.state = state
            session.wake()
            if state not in ("rejected", "cancelled"):
                self.sessions.pop(session_id, None)

    def cancel_all(self) -> None:
        for session in list(self.sessions.values()):
            session.state = "cancelled"
            session.wake()
        self.sessions.clear()
