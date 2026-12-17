"""Regression, security, and qualification tests for Seamless Connectivity V1."""
import asyncio
import importlib.util
import json
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from raven.peers.console import ALIASES, COMMANDS, Peers
from raven.peers.discovery import LocalDiscovery, PACKET_LIMIT, PEER_TTL, same_lan
from raven.peers.pairing import (
    PEER_ATTEMPT_LIMIT,
    PairingManager,
    confirm_mac,
    derive_sas_and_key,
    hkdf_sha256,
    make_commitment,
    verify_commitment,
    verify_confirm_mac,
)

HOST = "127.0.0.1"


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AddressScopeTests(unittest.TestCase):
    def test_same_lan_admits_local_ipv6_paths_iroh_may_select(self):
        from ipaddress import IPv6Network
        own = [IPv6Network("2001:db8:950:b67::/64")]
        for host in ("192.168.1.5", "10.0.0.2", "127.0.0.1", "[::1]", "[fe80::1%en0]", "[fd12::5]",
                     "[2001:db8:950:b67:14d9::1]", "[::ffff:192.168.1.5]"):
            self.assertTrue(same_lan(host, own), host)
        for host in ("", "8.8.8.8", "100.64.0.1", "[2001:db8:1::1]", "[::ffff:8.8.8.8]", "relay", "[zz::1]"):
            self.assertFalse(same_lan(host, own), host)
        self.assertFalse(same_lan("[2001:db8:950:b67::1]"))


class PairingCryptoAndStateTests(unittest.TestCase):
    def test_hkdf_sha256_matches_rfc5869_vector_a1(self):
        ikm = bytes.fromhex("0b" * 22)
        salt = bytes.fromhex("000102030405060708090a0b0c")
        info = bytes.fromhex("f0f1f2f3f4f5f6f7f8f9")
        expected = bytes.fromhex(
            "3cb25f25faacd57a90434f64d0362f2a"
            "2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
            "34007208d5b887185865"
        )
        self.assertEqual(hkdf_sha256(salt, ikm, info, 42), expected)

    def test_commitment_binding_sas_format_and_role_separated_macs(self):
        id_a = secrets.token_hex(32)
        id_b = secrets.token_hex(32)
        id_e = secrets.token_hex(32)
        sid = secrets.token_hex(16)
        n_a, n_b = secrets.token_bytes(32), secrets.token_bytes(32)

        commit = make_commitment(id_a, id_b, n_a)
        self.assertTrue(verify_commitment(commit, id_a, id_b, n_a))
        self.assertFalse(verify_commitment(commit, id_a, id_b, secrets.token_bytes(32)))
        self.assertFalse(verify_commitment(commit, id_e, id_b, n_a))
        self.assertFalse(verify_commitment(commit, id_a, id_e, n_a))
        self.assertFalse(verify_commitment(commit, id_b, id_a, n_a))

        sas, key = derive_sas_and_key(sid, id_a, id_b, n_a, n_b)
        self.assertRegex(sas, r"^\d{3} \d{3}$")
        # Swapping roles or changing any input changes SAS/key.
        sas_rev, key_rev = derive_sas_and_key(sid, id_b, id_a, n_a, n_b)
        self.assertNotEqual(key, key_rev)
        _, key_other_sid = derive_sas_and_key(secrets.token_hex(16), id_a, id_b, n_a, n_b)
        self.assertNotEqual(key, key_other_sid)

        mac_i = confirm_mac(key, "initiator", sid, id_a, id_b)
        mac_r = confirm_mac(key, "responder", sid, id_a, id_b)
        self.assertNotEqual(mac_i, mac_r)
        self.assertTrue(verify_confirm_mac(mac_i, key, "initiator", sid, id_a, id_b))
        self.assertFalse(verify_confirm_mac(mac_i, key, "responder", sid, id_a, id_b))
        self.assertTrue(verify_confirm_mac(mac_r, key, "responder", sid, id_a, id_b))
        self.assertFalse(verify_confirm_mac(mac_r, key, "initiator", sid, id_a, id_b))

    def test_pairing_manager_replay_rate_limit_and_expiry(self):
        mgr = PairingManager(ttl=0.05)
        me, peer = secrets.token_hex(32), secrets.token_hex(32)
        sid = secrets.token_hex(16)
        n_i = secrets.token_bytes(32)
        commit = make_commitment(peer, me, n_i)

        status, sess = mgr.accept_init(me, peer, "Peer", "127.0.0.1:5000", sid, commit)
        self.assertEqual(status, "ok")
        self.assertIsNotNone(sess)
        # Replay of same session_id is rejected.
        self.assertEqual(mgr.accept_init(me, peer, "Peer", "127.0.0.1:5000", sid, commit)[0], "replay")
        # Wrong reveal fails commitment check and aborts session.
        self.assertIsNone(mgr.accept_reveal(peer, sid, secrets.token_bytes(32).hex()))
        self.assertIsNone(mgr.get(sid))

        # Expiry removes stale session.
        sid2 = secrets.token_hex(16)
        status2, _ = mgr.accept_init(me, peer, "Peer", "127.0.0.1:5000", sid2, commit)
        self.assertEqual(status2, "ok")
        time.sleep(0.08)
        self.assertIsNone(mgr.accept_reveal(peer, sid2, n_i.hex()))

        # Rate limit caps per-peer attempts.
        mgr2 = PairingManager(ttl=60.0)
        for _ in range(PEER_ATTEMPT_LIMIT):
            st, _ = mgr2.accept_init(me, peer, "Peer", "127.0.0.1:5000", secrets.token_hex(16), commit)
            self.assertEqual(st, "ok")
        self.assertEqual(
            mgr2.accept_init(me, peer, "Peer", "127.0.0.1:5000", secrets.token_hex(16), commit)[0],
            "rate_limited",
        )


class DiscoverySecurityTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_filtering_spoofing_bounds_and_staleness(self):
        me = secrets.token_hex(32)
        friend = secrets.token_hex(32)
        disc = LocalDiscovery(
            me, "Mac", 50000, lambda: ["127.0.0.1"],
            port=0, loopback_only=False, known_friends=lambda: [friend],
        )

        # Self advertisement ignored.
        self_pkt = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": me, "n": "Mac", "p": 50000}).encode()
        disc._on_datagram(self_pkt, ("192.168.1.10", 45829))
        self.assertFalse(disc.peers)

        # Public IP, oversized packet, invalid JSON, bad version, ANSI name rejected.
        bad_id = secrets.token_hex(32)
        valid_pkt = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": bad_id, "n": "Peer", "p": 50001}).encode()
        disc._on_datagram(valid_pkt, ("203.0.113.5", 45829))
        disc._on_datagram(b"x" * (PACKET_LIMIT + 1), ("192.168.1.11", 45829))
        disc._on_datagram(b"not-json", ("192.168.1.11", 45829))
        disc._on_datagram(
            json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": bad_id, "n": "\x1b[2J", "p": 50001}).encode(),
            ("192.168.1.11", 45829),
        )
        self.assertFalse(disc.peers)

        # Legitimate friend advertisement from real IP + spoofed advertisement from another IP
        # both stored as bounded hints without overwriting real IP; forged bye from wrong IP cannot evict real IP.
        fpkt = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": friend, "n": "Friend", "p": 51000}).encode()
        disc._on_datagram(fpkt, ("192.168.1.20", 45829))
        spoof = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": friend, "n": "Evil", "p": 61000}).encode()
        disc._on_datagram(spoof, ("192.168.1.99", 45829))
        self.assertIn("192.168.1.20:51000", disc.candidate_addrs(friend))
        self.assertIn("192.168.1.99:61000", disc.candidate_addrs(friend))

        forged_bye = json.dumps({"r": "raven-lan", "v": 1, "t": "b", "id": friend, "n": "Friend", "p": 51000}).encode()
        disc._on_datagram(forged_bye, ("192.168.1.99", 45829))
        self.assertIn("192.168.1.20:51000", disc.candidate_addrs(friend))

        # Per-IP flood bounded (MAX_PEERS_PER_IP = 8).
        disc._arrivals.clear()
        for i in range(15):
            pkt = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": secrets.token_hex(32), "n": f"P{i}", "p": 52000 + i}).encode()
            disc._on_datagram(pkt, ("192.168.1.77", 45829))
        from_flooder = [p for p in disc.peers.values() if any(a.startswith("192.168.1.77:") for a in p.addrs)]
        self.assertLessEqual(len(from_flooder), 8)

        # Stale entries pruned after PEER_TTL.
        disc.prune(time.monotonic() + PEER_TTL + 1.0)
        self.assertFalse(disc.peers)


class ConsoleAndTUITests(unittest.TestCase):
    def test_command_surface_simplified_without_extra_commands(self):
        cmds = [cmd for cmd, _ in COMMANDS]
        self.assertEqual(cmds, ["/online", "/friends", "/offline"])
        self.assertEqual(set(ALIASES), {"/talk", "/leave", "/invite", "/add"})

    def test_talk_first_time_install_and_activation_consent_and_offline_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ui = Peers(None, self.fail)
            with (patch("raven.peers.console.interactive", return_value=True),
                  patch("raven.setup.peers.transport_available", return_value=False),
                  patch("raven.setup.peers.install_transport") as install,
                  patch("raven.peers.console.peer_home", return_value=root),
                  patch("raven.peers.console.Network") as net_cls):
                # Declining install stays offline without side effects.
                self.assertIn("Install verified Iroh", ui.handle("/talk"))
                self.assertIn("Offline", ui.handle("n"))
                install.assert_not_called()
                net_cls.assert_not_called()

                # Accepting install, then cancelling the network choice, stays offline.
                self.assertIn("Install verified Iroh", ui.handle("/talk"))
                choice = ui.handle("y")
                install.assert_called_once()
                for disclosure in ("1. Local network only", "2. Internet and local network",
                                   "relay.n0.iroh.link", "dns.iroh.link", "end-to-end encrypted"):
                    self.assertIn(disclosure, choice)
                self.assertIn("Offline", ui.handle(""))
                net_cls.assert_not_called()

                # Choosing a mode, then declining the display name, still stays offline.
                self.assertIn("Install verified Iroh", ui.handle("/talk"))
                self.assertIn("How should Raven connect", ui.handle("y"))
                self.assertIn("display name", ui.handle("2"))
                self.assertIn("Offline", ui.handle(""))
                net_cls.assert_not_called()

            # /offline cleanly closes network and resets talking state.
            fake_net = Mock()
            ui.network = fake_net
            ui.talking = ("a" * 64, "Aldi")
            with patch("raven.peers.console.interactive", return_value=True):
                self.assertIn("Offline", ui.handle("/offline"))
            fake_net.close.assert_called_once()
            self.assertIsNone(ui.network)
            self.assertIsNone(ui.talking)

    def test_duplicate_names_and_remote_request_never_steals_chat_input(self):
        with patch("raven.peers.console.interactive", return_value=True):
            notices = []
            ui = Peers(None, notices.append)
            ui.network = Mock()
            k_friend = "a" * 64
            k_spoof = "b" * 64
            k_win1 = "c" * 64
            k_win2 = "d" * 64

            directory = {
                "requests": [],
                "legacy_pending": [],
                "friends": [(k_friend, "Aldi", "online", False)],
                "nearby": [(k_spoof, "Aldi"), (k_win1, "Windows Raven"), (k_win2, "Windows Raven")],
                "discovery_active": True,
                "discovery_error": None,
            }
            ui.network.call.side_effect = lambda fn, **kw: directory
            menu = ui.handle("/talk")
            self.assertIn("Friends", menu)
            self.assertIn("Nearby", menu)
            # Duplicate names disambiguated with short IDs; saved friend stays under Friends.
            self.assertIn(f"1. Aldi [{k_friend[:6]}] — Online", menu)
            self.assertIn(f"2. Aldi [{k_spoof[:6]}]", menu)
            self.assertIn(f"3. Windows Raven [{k_win1[:6]}]", menu)
            self.assertIn(f"4. Windows Raven [{k_win2[:6]}]", menu)

            # Cancelling menu returns cleanly; ordinary input "y" while talking is sent as chat, NEVER pairing consent!
            self.assertIn("cancelled", ui.handle("").lower())
            ui.talking = (k_friend, "Aldi")
            ui.network.call.side_effect = lambda fn, **kw: 1.5
            self.assertIn("Delivered", ui.handle("y"))

    def test_tui_talk_menu_escape_and_approval_isolation(self):
        from raven.tui.dependencies import _load_tui
        from raven.tui.app import _tui
        try:
            _load_tui()
        except Exception:
            self.skipTest("prompt_toolkit unavailable")
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        shown_choice, shown_menu, cancelled_msg = threading.Event(), threading.Event(), threading.Event()
        trace = []

        class Output(DummyOutput):
            def write(self, data):
                trace.append(data)
                text = "".join(trace)
                if "How should Raven connect" in text:
                    shown_choice.set()
                if "Windows Raven" in text:
                    shown_menu.set()
                if "Cancelled." in text:
                    cancelled_msg.set()

        fake_dir = {
            "requests": [], "legacy_pending": [],
            "friends": [("a" * 64, "Aldi", "online", False)],
            "nearby": [("b" * 64, "Windows Raven")],
            "discovery_active": True, "discovery_error": None,
        }
        fake_net = Mock(id="1" * 64)
        fake_net.call.side_effect = lambda fn, **kw: fake_dir

        with (tempfile.TemporaryDirectory() as tmp,
              patch("raven.peers.console.interactive", return_value=True),
              patch("raven.setup.peers.transport_available", return_value=True),
              patch("raven.peers.console.peer_home", return_value=Path(tmp)),
              patch("raven.peers.console.Network", return_value=fake_net),
              create_pipe_input() as pipe,
              create_app_session(input=pipe, output=Output())):
            (Path(tmp) / "contacts.sqlite3").touch()

            def drive():
                time.sleep(0.15)
                pipe.send_text("/talk\r")
                if shown_choice.wait(4):
                    pipe.send_text("1\r")
                if shown_menu.wait(4):
                    pipe.send_bytes(b"\x1b")  # Esc cancels /talk dialog cleanly
                    cancelled_msg.wait(4)
                pipe.send_text("/exit\r")

            worker = threading.Thread(target=drive, daemon=True)
            worker.start()
            code = _tui(None, None, None, "No model", max_tokens=256)
            worker.join(3)
        self.assertEqual(code, 0)
        self.assertTrue(shown_menu.is_set(), "".join(trace)[-500:])
        self.assertTrue(cancelled_msg.is_set(), "".join(trace)[-500:])
        fake_net.close.assert_called()


@unittest.skipUnless(importlib.util.find_spec("iroh"), "Install optional peer requirements")
class SeamlessIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.disc_port = _free_udp_port()

    async def _make_node(self, folder, name, *, discovery_port=None, ai_handler=None, ai_available=lambda: False):
        from raven.peers.node import Node
        notices = []
        node = Node(
            self.root / folder, name, notices.append,
            ai_handler=ai_handler, ai_available=ai_available,
            discovery_port=self.disc_port if discovery_port is None else discovery_port,
        )
        await node.start(HOST)
        self.addAsyncCleanup(node.close)
        return node, notices

    async def test_three_devices_discovery_sas_pairing_and_default_deny_ai(self):
        a, notices_a = await self._make_node("A", "Mac Raven", ai_handler=lambda *_: "4", ai_available=lambda: True)
        b, notices_b = await self._make_node("B", "Windows Raven")
        c, _ = await self._make_node("C", "Linux Raven")

        t0 = time.monotonic()
        found = await a.discover(wait=0.3)
        disc_ms = (time.monotonic() - t0) * 1000
        ids = {p.peer_id for p in found}
        self.assertEqual(ids, {b.id, c.id})
        self.assertNotIn(a.id, ids)
        self.assertLess(disc_ms, 3000.0)

        # Initiator starts SAS pairing with B.
        sess_a = await a.start_pair(b.id, "Windows Raven")
        sess_b = b.pairing.incoming_for(a.id)
        self.assertIsNotNone(sess_b)
        self.assertEqual(sess_a.sas, sess_b.sas)
        self.assertRegex(sess_a.sas, r"^\d{3} \d{3}$")
        self.assertTrue(any("Pairing request from Mac Raven" in m for m in notices_b))
        # Neither side is trusted before mutual confirmation!
        self.assertNotIn(b.id, a.book.peers())
        self.assertNotIn(a.id, b.book.peers())

        # Both confirm concurrently (initiator first, responder shortly after).
        async def approve_b():
            await asyncio.sleep(0.05)
            return await b.confirm_pair(sess_b.session_id, True)

        res_a, res_b = await asyncio.gather(a.confirm_pair(sess_a.session_id, True), approve_b())
        self.assertEqual(res_a, ("connected", b.id, "Windows Raven"))
        self.assertEqual(res_b, ("connected", a.id, "Mac Raven"))

        # Messaging works immediately; C remains in Nearby; AI remains default-deny!
        self.assertGreater(await a.send(b.id, "Hello Windows!"), 0)
        self.assertGreater(await b.send(a.id, "Hello Mac!"), 0)
        self.assertTrue(any("Hello Mac!" in m for m in notices_a))
        directory = await a.talk_directory(wait=0.1)
        self.assertEqual([f[0] for f in directory["friends"]], [b.id])
        self.assertEqual([n[0] for n in directory["nearby"]], [c.id])
        with self.assertRaisesRegex(PermissionError, "not enabled"):
            await b.ask_ai(a.id, "What is 2+2?")

    async def test_responder_approves_first_and_simultaneous_glare_tiebreak(self):
        a, _ = await self._make_node("A", "Alpha")
        b, _ = await self._make_node("B", "Beta")
        await a.discover(wait=0.2)
        await b.discover(wait=0.2)

        # Simultaneous initiation (glare) resolves to the exact same SAS on both devices!
        sa, sb = await asyncio.gather(a.start_pair(b.id, "Beta"), b.start_pair(a.id, "Alpha"))
        self.assertEqual(sa.session_id, sb.session_id)
        self.assertEqual(sa.sas, sb.sas)

        # Responder confirms BEFORE initiator confirms.
        responder, s_resp = (b, sb) if sb.role == "responder" else (a, sa)
        initiator, s_init = (a, sa) if sa.role == "initiator" else (b, sb)

        async def init_later():
            await asyncio.sleep(0.08)
            return await initiator.confirm_pair(s_init.session_id, True)

        r_resp, r_init = await asyncio.gather(responder.confirm_pair(s_resp.session_id, True), init_later())
        self.assertEqual(r_resp[0], "connected")
        self.assertEqual(r_init[0], "connected")
        self.assertGreater(await a.send(b.id, "Glare resolved"), 0)

    async def test_rejected_cancelled_expired_and_partial_pairing_recovery(self):
        a, _ = await self._make_node("A", "Alice")
        b, _ = await self._make_node("B", "Bob")
        await a.discover(wait=0.2)

        # 1. Responder declines while initiator is waiting.
        sa = await a.start_pair(b.id, "Bob")
        sb = b.pairing.incoming_for(a.id)

        async def decline_b():
            await asyncio.sleep(0.05)
            return await b.confirm_pair(sb.session_id, False)

        ra, rb = await asyncio.gather(a.confirm_pair(sa.session_id, True), decline_b())
        self.assertEqual(ra[0], "rejected")
        self.assertEqual(rb[0], "cancelled")
        self.assertNotIn(b.id, a.book.peers())
        self.assertNotIn(a.id, b.book.peers())

        # 2. Initiator cancels while responder already approved and is waiting.
        sa2 = await a.start_pair(b.id, "Bob")
        sb2 = b.pairing.incoming_for(a.id)

        async def cancel_a():
            await asyncio.sleep(0.05)
            return await a.confirm_pair(sa2.session_id, False)

        rb2, ra2 = await asyncio.gather(b.confirm_pair(sb2.session_id, True), cancel_a())
        self.assertEqual(rb2[0], "cancelled")
        self.assertEqual(ra2[0], "cancelled")
        self.assertNotIn(b.id, a.book.peers())
        self.assertNotIn(a.id, b.book.peers())

        # 3. Expired session refuses confirmation.
        b.pairing.ttl = 0.05
        sa3 = await a.start_pair(b.id, "Bob")
        await asyncio.sleep(0.08)
        with self.assertRaises(TimeoutError):
            await a.confirm_pair(sa3.session_id, True)
        b.pairing.ttl = 120.0
        self.assertNotIn(b.id, a.book.peers())

        # 4. Partial completion recovery: Bob already has Alice saved as friend, Alice does not.
        b.book.set(a.id, "Alice", f"127.0.0.1:{a.port}", "friend")
        sa4 = await a.start_pair(b.id, "Bob")
        sb4 = b.pairing.incoming_for(a.id)
        self.assertIsNotNone(sb4)
        self.assertEqual(sa4.sas, sb4.sas)
        ra4, rb4 = await asyncio.gather(a.confirm_pair(sa4.session_id, True), b.confirm_pair(sb4.session_id, True))
        self.assertEqual((ra4[0], rb4[0]), ("connected", "connected"))
        self.assertGreater(await a.send(b.id, "Recovered"), 0)

    async def test_restart_address_change_network_interruption_and_identity_change(self):
        from raven.peers.node import Node
        a, _ = await self._make_node("A", "Mac")
        b, _ = await self._make_node("B", "Windows")
        await a.discover(wait=0.2)
        sa = await a.start_pair(b.id, "Windows")
        sb = b.pairing.incoming_for(a.id)
        await asyncio.gather(a.confirm_pair(sa.session_id, True), b.confirm_pair(sb.session_id, True))
        b_id, old_b_port = b.id, b.port

        # Simulate network interruption: B goes offline; A reports failure cleanly.
        await b.close()
        with patch("raven.peers.node.TIMEOUT", 0.2):
            self.assertEqual(await a.status(b_id), "offline or unapproved")
            with self.assertRaises(Exception):
                await a.send(b_id, "while offline")

        # Simulate DHCP IP + port change: corrupt A's stored hint to a dead LAN IP and restart B on a brand new port!
        a.book.update_hint(b_id, "10.255.255.1:59999")
        a.verified_addrs.clear()
        b2 = Node(self.root / "B", discovery_port=self.disc_port)
        b2.book.set_port(0)  # Force a fresh port (different from old_b_port)
        await b2.start(HOST)
        self.addAsyncCleanup(b2.close)
        self.assertEqual(b2.id, b_id)
        self.assertNotEqual(b2.port, old_b_port)

        # A automatically rediscovers and reconnects WITHOUT re-pairing!
        t0 = time.monotonic()
        self.assertEqual(await a.status(b_id), "online")
        reconnect_ms = (time.monotonic() - t0) * 1000
        self.assertLess(reconnect_ms, 3000.0)
        self.assertGreater(await a.send(b_id, "After IP and port change"), 0)
        self.assertIn(f"127.0.0.1:{b2.port}", a.book.peers()[b_id][1])

        # Simulate identity change: new key with SAME name "Windows" on same IP -> NEVER trusted automatically!
        await b2.close()
        impostor, _ = await self._make_node("B_new_key", "Windows")
        self.assertNotEqual(impostor.id, b_id)
        directory = await a.talk_directory(wait=0.3)
        self.assertEqual(directory["friends"][0][0], b_id)
        self.assertNotIn(directory["friends"][0][2], ("online", "online+ai"))
        self.assertIn((impostor.id, "Windows"), directory["nearby"])
        with self.assertRaises(PermissionError):
            await impostor.send(a.id, "Impersonating old Windows")

    async def test_spoofed_discovery_replay_wire_attacks_and_blocked_contacts(self):
        from raven.peers.node import CONTROL, address, exchange
        a, _ = await self._make_node("A", "Alice")
        b, _ = await self._make_node("B", "Bob")
        eve, _ = await self._make_node("E", "Alice")  # Same display name as Alice!
        await a.discover(wait=0.2)

        # Pair Alice and Bob.
        sa = await a.start_pair(b.id, "Bob")
        sb = b.pairing.incoming_for(a.id)
        await asyncio.gather(a.confirm_pair(sa.session_id, True), b.confirm_pair(sb.session_id, True))

        # Eve injects a forged UDP discovery advertisement claiming Bob's ID at Eve's port!
        dropped_before = a.discovery.dropped_packets
        forged = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": b.id, "n": "EvilBob", "p": eve.port, "ts": int(time.time() * 1000)}).encode()
        a.discovery._on_datagram(forged, ("127.0.0.1", 45829))
        # Also try forging a signature signed with Eve's key while claiming Bob's ID!
        from raven.peers.discovery import discovery_sign_bytes
        ts_now = int(time.time() * 1000) + 1000
        eve_sig = eve.endpoint.secret_key().sign(discovery_sign_bytes("a", b.id, "127.0.0.1", eve.port, ts_now, "EvilBob")).to_bytes().hex()
        forged_signed = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": b.id, "n": "EvilBob", "p": eve.port, "ts": ts_now, "s": eve_sig}).encode()
        a.discovery._on_datagram(forged_signed, ("127.0.0.1", 45829))
        # Also try replaying a legitimate Bob packet from a DIFFERENT IP (bound to sender IP)!
        bob_ts = int(time.time() * 1000) + 2000
        bob_sig = b.endpoint.secret_key().sign(discovery_sign_bytes("a", b.id, "127.0.0.1", b.port, bob_ts, "Bob")).to_bytes().hex()
        bob_pkt = json.dumps({"r": "raven-lan", "v": 1, "t": "a", "id": b.id, "n": "Bob", "p": b.port, "ts": bob_ts, "s": bob_sig}).encode()
        a.discovery._on_datagram(bob_pkt, ("192.168.1.99", 45829))
        self.assertGreaterEqual(a.discovery.dropped_packets, dropped_before + 3)
        # Alice STILL connects to real Bob (name preserved as "Bob") and rejects Eve's key!
        self.assertEqual(await a.status(b.id), "online")
        self.assertEqual(a.book.peers()[b.id][0], "Bob")
        self.assertNotIn(f"127.0.0.1:{eve.port}", a.verified_addrs.get(b.id, []))

        # Wire-level commitment forgery & MAC forgery & replay attempts by Eve against Alice.
        sid = secrets.token_hex(16)
        conn = await eve.endpoint.connect(address(a.ticket), CONTROL)
        try:
            init = json.loads((await exchange(conn, json.dumps(
                ["pair_init", sid, "Alice", make_commitment(eve.id, a.id, secrets.token_bytes(32)), eve.port]
            ).encode(), 2048)).decode())
            self.assertTrue(init["ok"])
        finally:
            conn.close(0, b"done")

        # Replay exact same session_id -> rejected.
        conn = await eve.endpoint.connect(address(a.ticket), CONTROL)
        try:
            replay = json.loads((await exchange(conn, json.dumps(
                ["pair_init", sid, "Alice", "0" * 64, eve.port]
            ).encode(), 2048)).decode())
            self.assertFalse(replay["ok"])
            self.assertEqual(replay["code"], "replay")
        finally:
            conn.close(0, b"done")

        # Wrong nonce reveal -> rejected by commitment check!
        conn = await eve.endpoint.connect(address(a.ticket), CONTROL)
        try:
            bad_rev = json.loads((await exchange(conn, json.dumps(
                ["pair_reveal", sid, secrets.token_bytes(32).hex()]
            ).encode(), 2048)).decode())
            self.assertFalse(bad_rev["ok"])
        finally:
            conn.close(0, b"done")

        # Eve initiates valid pair_init + pair_reveal, then sends forged confirm MAC -> rejected!
        sid2, n_e = secrets.token_hex(16), secrets.token_bytes(32)
        for pkt in (
            ["pair_init", sid2, "Eve", make_commitment(eve.id, a.id, n_e), eve.port],
            ["pair_reveal", sid2, n_e.hex()],
        ):
            conn = await eve.endpoint.connect(address(a.ticket), CONTROL)
            try:
                res = json.loads((await exchange(conn, json.dumps(pkt).encode(), 2048)).decode())
                self.assertTrue(res["ok"])
            finally:
                conn.close(0, b"done")
        conn = await eve.endpoint.connect(address(a.ticket), CONTROL)
        try:
            bad_mac = json.loads((await exchange(conn, json.dumps(
                ["pair_confirm", sid2, "f" * 64]
            ).encode(), 2048)).decode())
            self.assertFalse(bad_mac["ok"])
            self.assertEqual(bad_mac["code"], "invalid")
        finally:
            conn.close(0, b"done")
        self.assertNotIn(eve.id, a.book.peers())

        # Blocking an unknown requester persists in SQLite and blocks future pairing + hides from Nearby!
        await eve.start_pair(a.id, "Alice")
        self.assertIsNotNone(a.pairing.incoming_for(eve.id))
        await a.remove(eve.id, block=True)
        self.assertEqual(a.book.peers()[eve.id][2], "blocked")
        with self.assertRaises(PermissionError):
            await eve.start_pair(a.id, "Alice")
        directory = await a.talk_directory(wait=0.2)
        self.assertNotIn(eve.id, [k for k, _ in directory["nearby"]])
        self.assertNotIn(eve.id, [s.peer_id for s in directory["requests"]])

    async def test_discovery_blocked_graceful_fallback_to_manual_invite_add(self):
        # Simulate discovery blocked by OS/firewall (port=0 / bind OSError).
        a, _ = await self._make_node("A", "Alice", discovery_port=0)
        b, _ = await self._make_node("B", "Bob", discovery_port=0)
        self.assertFalse(a.discovery_status()[0])
        self.assertFalse(b.discovery_status()[0])
        directory = await a.talk_directory(wait=0.1)
        self.assertFalse(directory["discovery_active"])
        self.assertEqual(directory["nearby"], [])

        # Manual /invite and /add fallback still works, with the same SAS confirmation.
        session = await b.add(a.invite())
        incoming = a.pairing.incoming_for(b.id)
        self.assertEqual(incoming.sas, session.sas)
        await asyncio.gather(b.confirm_pair(session.session_id, True), a.confirm_pair(incoming.session_id, True))
        self.assertGreater(await b.send(a.id, "Fallback invite worked"), 0)
        self.assertEqual(await a.status(b.id), "online")


if __name__ == "__main__":
    unittest.main()
