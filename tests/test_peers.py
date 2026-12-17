"""Offline controls, P2P Communication V1 and compute-retirement verification."""
import asyncio
import importlib.util
import inspect
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import Mock, patch

from raven.errors import RavenError
from raven.models.manager import managed_models
from raven.peers.console import COMMANDS, Peers
from raven.peers.store import Book

HOST = "127.0.0.1"


async def pair_by_invitation(inviter, invitee):
    """/invite on inviter, /add on invitee, then both confirm the matching SAS code."""
    session = await invitee.add(inviter.invite())
    incoming = inviter.pairing.incoming_for(invitee.id)
    assert incoming is not None and incoming.sas == session.sas
    return await asyncio.gather(invitee.confirm_pair(session.session_id, True),
                                inviter.confirm_pair(incoming.session_id, True))


class PeerControls(unittest.TestCase):
    def test_owner_only_separate_history_and_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = Book(Path(tmp), "Me")
            self.addCleanup(book.db.close)
            book.set("k", "Alex", "ticket", "pending")
            with self.assertRaises(PermissionError):
                book.record("k", False, "/workspace .")
            book.set("k", "Alex", "ticket", "friend")
            for text in ("", "\x1b[2J", "question\n/exit", "é" * 2049):
                with self.assertRaises(ValueError):
                    book.record("k", False, text)
            book.record("k", False, "/workspace .")
            self.assertEqual(book.history("k"), [(0, "/workspace .")])
            book.remove("k", True)
            self.assertFalse(book.history("k"))
            with self.assertRaises(PermissionError):
                book.set("k", "Alex", "ticket", "friend")
            book.remove("k", False)
            self.assertFalse(book.peers())
            book.db.close()

    def test_distributed_compute_retired(self):
        from raven.cli import main
        from raven.engine import profiles
        from raven.models.manager import ModelManager
        from raven.setup import peers as setup_peers

        self.assertNotIn("/compute", dict(COMMANDS))
        for retired in ("raven.peers.worker", "raven.peers.compute", "raven.peers.bridge", "raven.peers.requests"):
            self.assertIsNone(importlib.util.find_spec(retired))
        self.assertFalse(hasattr(profiles, "distributed"))
        self.assertFalse(hasattr(ModelManager, "set_compute"))
        self.assertFalse(hasattr(setup_peers, "install_compute"))
        with self.assertRaises(SystemExit) as exit_info:
            main(["--worker"])
        self.assertEqual(exit_info.exception.code, 2)

    def test_noninteractive_never_opens_network(self):
        with patch("raven.peers.console.interactive", return_value=False):
            ui = Peers(None, self.fail)
            self.assertIn("interactive", ui.handle("/online"))
            self.assertIsNone(ui.network)

    def test_ai_consent_menu_and_model_free_reporting(self):
        with patch("raven.peers.console.interactive", return_value=True):
            ui = Peers(None, self.fail)
            ui.network = Mock()
            node = Mock()
            node.book.peers.return_value = {"abcdef1234567890": ("Alice", "ticket", "friend")}
            node.ai_enabled.return_value = False
            node.status = Mock(return_value="online")

            async def fake_status(_key):
                return "online"

            node.status = fake_status
            ui.network.call.side_effect = lambda fn, **kwargs: (
                asyncio.run(fn(node)) if inspect.iscoroutinefunction(fn) or fn.__name__ == "contacts" else fn(node)
            )
            menu = ui.handle("/friends")
            self.assertIn("Alice", menu)
            options = ui.handle("1")
            self.assertIn("Allow this friend to ask my Raven", options)
            confirm = ui.handle("1")
            self.assertIn("No local model", confirm)
            self.assertIn("Cancelled", ui.handle(""))
            node.allow_ai.assert_not_called()

            # Explicit consent enables AI replies
            ui.handle("/friends")
            ui.handle("1")
            ui.handle("1")
            enabled = ui.handle("y")
            self.assertIn("enabled", enabled)
            node.allow_ai.assert_called_once_with("abcdef1234567890", True)

            # Model-free device refuses @ravens without downloading
            ui.talking = ("abcdef1234567890", "Alice")
            reply = ui.handle("@ravens hello")
            self.assertIn("No local model available", reply)

    def test_remote_ai_busy_never_interrupts_owner(self):
        from raven import paths
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with patch.object(paths, "_ROOT", root), managed_models(deferred=True) as manager:
                with patch.object(manager, "_operations", Mock(active=object())):
                    self.assertIsNone(manager.run_isolated("sys", "hi"))


@unittest.skipUnless(importlib.util.find_spec("iroh"), "Install optional peer requirements")
class PathLabels(unittest.TestCase):
    def test_direct_is_claimed_only_for_a_selected_ip_path_that_received_packets(self):
        from types import SimpleNamespace
        from raven.peers.console import _link_text, _talk_status
        from raven.peers.node import Node

        def path(addr, *, relay=False, selected=True, rx=3, rtt=21):
            return SimpleNamespace(is_selected=selected, is_relay=relay, is_ip=not relay, remote_addr=addr,
                                   rtt_ms=rtt, stats=SimpleNamespace(udp_rx_datagrams=rx))
        node = Node.__new__(Node)
        node.endpoint = None
        label = lambda *paths: node.path(SimpleNamespace(paths=lambda: list(paths)))[0]
        self.assertEqual(label(path("relay", relay=True)), "Relayed Internet")
        self.assertEqual(label(path("203.0.113.5:4433", selected=False), path("relay", relay=True)), "Relayed Internet")
        self.assertIsNone(label(path("203.0.113.5:4433", rx=0)))
        self.assertEqual(label(path("192.168.1.20:4433")), "Direct LAN")
        self.assertEqual(label(path("[fe80::1%en0]:4433")), "Direct LAN")
        self.assertEqual(label(path("203.0.113.5:4433")), "Direct Internet")
        self.assertEqual(label(path("[2001:db8::5]:4433")), "Direct Internet")

        direct = {"path": "Direct Internet", "rtt_ms": 23, "connect_ms": 610.4, "via": "Relayed Internet"}
        self.assertEqual(_talk_status("online", direct), "Online · Direct Internet · 23 ms")
        self.assertEqual(_link_text(direct, detail=True),
                         "Direct Internet · RTT 23 ms · connected in 610 ms · started via relay")
        self.assertEqual(_talk_status("offline or unapproved", {"path": "Unreachable"}), "Unreachable")
        self.assertEqual(_talk_status("offline or unapproved", direct), "Offline")
        self.assertEqual(_talk_status("online+ai", {"path": "Connecting"}), "Online (Raven AI) · Connecting")


@unittest.skipUnless(importlib.util.find_spec("iroh"), "Install optional peer requirements")
class RealPeers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from raven.peers.node import Node
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.notices = {name: [] for name in "ABC"}
        self.a_calls = []

        def a_responder(peer_name, peer_key, sender_kind, text):
            self.a_calls.append((peer_name, peer_key, sender_kind, text))
            return f"A-Raven reply to {sender_kind}: {text}"

        self.a = Node(self.root / "A", "Alice", self.notices["A"].append,
                      ai_handler=a_responder, ai_available=lambda: True)
        self.b = Node(self.root / "B", "Bob", self.notices["B"].append)
        self.c = Node(self.root / "C", "Cara", self.notices["C"].append)
        for node in (self.a, self.b, self.c):
            await node.start(HOST)
            self.addAsyncCleanup(node.close)

    async def pair(self):
        await pair_by_invitation(self.a, self.b)

    async def test_invitations_and_unknown_peers(self):
        from raven.peers.node import invitation
        for text in ("garbage", self.a.ticket, "." + "9" * 32, self.a.ticket + ".123"):
            with self.assertRaises(ValueError):
                invitation(text)
        token = self.a.invite()
        session = await self.b.add(token)
        # The invitation only opens SAS pairing: nobody is trusted until both confirm the code.
        self.assertNotIn(self.a.id, self.b.book.peers())
        self.assertNotIn(self.b.id, self.a.book.peers())
        with self.assertRaisesRegex(RavenError, "already used"):
            await self.c.add(token)
        with self.assertRaises(Exception):
            await self.b.send(self.a.id, "premature")
        incoming = self.a.pairing.incoming_for(self.b.id)
        self.assertEqual(incoming.sas, session.sas)
        await asyncio.gather(self.b.confirm_pair(session.session_id, True),
                             self.a.confirm_pair(incoming.session_id, True))
        self.assertGreater(await self.b.send(self.a.id, "/workspace ."), 0)
        self.assertEqual(self.a.book.history(self.b.id), [(0, "/workspace .")])
        self.assertTrue(any("(human)" in msg for msg in self.notices["A"]))
        await self.a.remove(self.b.id, block=True)
        with self.assertRaises(Exception):
            await self.b.add(self.a.invite())
        self.assertFalse(self.a.book.history(self.b.id))

    async def test_pairing_across_networks_requires_a_one_use_invitation(self):
        from raven.peers.pairing import make_commitment
        stranger = secrets.token_hex(32)  # Never seen in LAN discovery and not on a LAN path.

        def init(*token):
            commit = make_commitment(stranger, self.a.id, secrets.token_bytes(32))
            return json.loads(self.a._control(stranger, ["pair_init", secrets.token_hex(16), "Eve", commit, 1234, *token], ""))

        self.assertEqual(init()["code"], "invite_required")
        self.assertEqual(init("0" * 32)["code"], "invalid")
        self.assertEqual(init("\u00e9" * 32)["code"], "invalid")
        token = self.a.invite().rsplit(".", 1)[1]
        self.assertTrue(init(token)["ok"])
        self.assertEqual(init(token)["code"], "invalid")
        self.assertEqual(self.a.pairing.get(next(iter(self.a.pairing.sessions))).peer_addr, "")
        self.assertNotIn(stranger, self.a.book.peers())

    async def test_reused_connection_survives_restart_and_never_duplicates_messages(self):
        from raven.peers.node import Node
        await self.pair()
        self.assertGreater(await self.b.send(self.a.id, "one"), 0)
        stale = self.b.conns[self.a.id]
        self.assertGreater(await self.b.send(self.a.id, "two"), 0)
        self.assertIs(self.b.conns[self.a.id], stale)  # Reused, so Iroh can keep a direct path.
        self.assertEqual(self.b.link(self.a.id)["path"], "Direct LAN")
        await self.a.close()
        restarted = Node(self.root / "A", ai_handler=lambda *_: "ok", ai_available=lambda: True)
        await restarted.start(HOST)
        self.addAsyncCleanup(restarted.close)
        self.assertGreater(await self.b.send(restarted.id, "three"), 0)
        self.assertIsNot(self.b.conns[restarted.id], stale)
        # A retried message id is acknowledged once and stored once.
        packet = ["message", "four", "f" * 32]
        for _ in range(2):
            self.assertEqual(await self.b._request(restarted.id, packet, reuse=True), b"ok")
        self.assertEqual([m for _, m in restarted.book.history(self.b.id)], ["one", "two", "three", "four"])

    async def test_protocol_and_control_limits_and_no_compute_alpn(self):
        from raven.peers.node import CONTROL, LIMIT, address, exchange
        await self.pair()
        for data in (b"!", b"{}", b'["message",null]', b'["shell","no"]',
                     b'["message","\\u001b"]', b"x" * (LIMIT + 1)):
            conn = await self.b.endpoint.connect(address(self.a.ticket), CONTROL)
            with self.assertRaises(Exception):
                await asyncio.wait_for(exchange(conn, data, 8), 3)
            conn.close(0, b"done")
        # Retired compute ALPNs and unknown protocols are refused at handshake.
        for proto in (b"raven/ggml/b13041/1", b"raven/compute/b13041/1", b"other/1"):
            with self.assertRaises(Exception):
                await asyncio.wait_for(self.b.endpoint.connect(address(self.a.ticket), proto), 3)
        self.assertFalse(self.a.book.history(self.b.id))
        self.assertGreaterEqual(self.a.rejected, 6)
        self.assertGreater(await self.b.send(self.a.id, "ok"), 0)

    async def test_persistence_offline_reconnect_and_timeout(self):
        from raven.peers.node import Node
        left, right = self.a.id, self.b.id
        await self.pair()
        await self.a.send(right, "hello")
        await self.a.close()
        with patch("raven.peers.node.TIMEOUT", .1):
            self.assertEqual(await self.b.status(left), "offline or unapproved")
        await self.b.close()
        a, b = (Node(self.root / x) for x in "AB")
        for node in (a, b):
            self.addAsyncCleanup(node.close)
            await node.start(HOST)
        self.assertEqual((a.id, b.id), (left, right))
        self.assertEqual(await b.status(left), "online")
        self.assertGreater(await b.send(left, "back online"), 0)
        self.assertEqual(a.book.history(right), [(1, "hello"), (0, "back online")])

    async def test_ai_unauthorized_by_default_and_revocation(self):
        await self.pair()
        self.assertEqual(await self.b.status(self.a.id), "online")
        with self.assertRaisesRegex(PermissionError, "not enabled"):
            await self.b.ask_ai(self.a.id, "What is 2+2?")
        self.assertFalse(self.a_calls)

        # Enable AI for Bob
        self.assertTrue(self.a.allow_ai(self.b.id, True))
        self.assertEqual(await self.b.status(self.a.id), "online+ai")
        answer, ms = await self.b.ask_ai(self.a.id, "What is 2+2?", sender_kind="human", hop=0)
        self.assertEqual(answer, "A-Raven reply to human: What is 2+2?")
        self.assertGreater(ms, 0)
        self.assertTrue(any("(AI)" in msg for msg in self.notices["A"]))

        # Disable AI immediately revokes access
        self.assertFalse(self.a.allow_ai(self.b.id, False))
        self.assertEqual(await self.b.status(self.a.id), "online")
        with self.assertRaisesRegex(PermissionError, "not enabled"):
            await self.b.ask_ai(self.a.id, "Still allowed?")

    async def test_raven_to_raven_and_loop_prevention(self):
        from raven.peers.node import CONTROL, address, exchange
        await self.pair()
        self.a.allow_ai(self.b.id, True)
        # Valid Raven-to-Raven hop=1
        answer, _ = await self.b.ask_ai(self.a.id, "Summarize status", sender_kind="raven", hop=1)
        self.assertEqual(answer, "A-Raven reply to raven: Summarize status")
        self.assertEqual(self.a_calls[-1][2], "raven")

        # Loop prevention: hop > 1 is rejected
        with self.assertRaises(ValueError):
            await self.b.ask_ai(self.a.id, "Loop!", sender_kind="raven", hop=2)
        conn = await self.b.endpoint.connect(address(self.a.ticket), CONTROL)
        try:
            with self.assertRaises(Exception):
                await asyncio.wait_for(
                    exchange(conn, json.dumps(["ai_request", "a" * 32, "raven", 2, "loop"]).encode(), 1024),
                    3,
                )
        finally:
            conn.close(0, b"done")

        # Duplicate request_id is rejected
        req_id = "b" * 32
        for expected_ok in (True, False):
            conn = await self.b.endpoint.connect(address(self.a.ticket), CONTROL)
            try:
                raw = await asyncio.wait_for(
                    exchange(conn, json.dumps(["ai_request", req_id, "human", 0, "once"]).encode(), 1024),
                    3,
                )
                data = json.loads(raw.decode())
                self.assertEqual(data["ok"], expected_ok)
            finally:
                conn.close(0, b"done")

    async def test_model_free_and_busy_and_rate_limit(self):
        await self.pair()
        # Model-free Bob allows human messaging, reports AI unavailable without downloading
        self.b.allow_ai(self.a.id, True)
        self.assertEqual(await self.a.status(self.b.id), "online")
        self.assertGreater(await self.a.send(self.b.id, "human msg"), 0)
        with self.assertRaisesRegex(RavenError, "no local model"):
            await self.a.ask_ai(self.b.id, "Are you there?")

        # Busy model on Alice returns busy error without interrupting
        self.a.allow_ai(self.b.id, True)
        self.a.ai_handler = lambda *_: None
        with self.assertRaisesRegex(RavenError, "busy"):
            await self.b.ask_ai(self.a.id, "Busy check")

        # Rate limit (6 requests per 60s)
        self.a.ai_handler = lambda _n, _k, _s, text: f"ok:{text}"
        self.a.ai_arrivals.clear()
        for i in range(6):
            reply, _ = await self.b.ask_ai(self.a.id, f"q{i}")
            self.assertEqual(reply, f"ok:q{i}")
        with self.assertRaisesRegex(RavenError, "Too many AI requests"):
            await self.b.ask_ai(self.a.id, "q7")

    async def test_non_lan_ticket_rejected(self):
        import iroh
        from raven.peers.node import address
        public = str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(self.a.endpoint.id(), None, ["203.0.113.5:1234"])))
        with self.assertRaises(ValueError):
            address(public)
