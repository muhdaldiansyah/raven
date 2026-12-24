"""Verification tests for Raven Unified Communication UX V1.

Covers all 18 verification criteria, including unit checks, prompt_toolkit interactive
TUI tests, and a real 80x24 PTY end-to-end interactive TUI test.
"""
import importlib.util
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

if os.name == "posix":
    import fcntl
    import pty
    import termios

from raven.chat import turn
from raven.glyphs import _ASCII_GLYPHS, _UNICODE_GLYPHS
from raven.peers.console import ALIASES, COMMANDS, Peers
from raven.peers.store import Book
from raven.tui import app as tui_app
from raven.tui import chrome, layout, render
from raven.tui.composer import Composer
from raven.tui.dependencies import _load_tui


class UnifiedRenderingAndStyleTests(unittest.TestCase):
    def test_drafting_is_visible_without_treating_status_as_answer_text(self):
        terminal = Mock(status="Generating...", first_visible=None)
        tui_app.Terminal.update_status(terminal, "Drafting...")
        parts = chrome.activity_fragments(80, _ASCII_GLYPHS, status=terminal.status, elapsed=1.5,
                                          spinner_tick=0, switching_model=False, has_text=False)
        self.assertIn("Drafting... 1.5s", "".join(text for _, text in parts))
        self.assertIsNone(terminal.first_visible)
        terminal.status = "Cancelling..."
        tui_app.Terminal.update_status(terminal, "Drafting...")
        self.assertEqual(terminal.status, "Cancelling...")

    def test_message_and_history_styling_never_dims_conversation_content(self):
        entries = [
            render.ConversationEntry("event", "Connected to teammate.", level="success"),
            render.ConversationEntry("message", "Hello!", sender="You", delivery=("delivered", "Delivered · 20 ms")),
            render.ConversationEntry("message", "Hello Mira!", sender="teammate"),
            render.ConversationEntry("message", "How are you?", sender="You", delivery=("delivered", "Delivered · 34 ms")),
            render.ConversationEntry("event", "Warning: Connection interrupted.", level="warn"),
            render.ConversationEntry("event", "Connection restored.", level="success"),
        ]
        frags = render._format_conversation(entries, 80, _UNICODE_GLYPHS)
        plain = "".join(t for _, t in frags)

        # Single-line compact format and explicit semantic labels, no decorative icons.
        self.assertIn("Connected to teammate.\n", plain)
        self.assertNotIn("✓", plain)
        self.assertIn("You › Hello!\n", plain)
        self.assertIn("teammate › Hello Mira!\n", plain)
        self.assertIn("You › How are you?\n", plain)
        self.assertIn("Delivered · 34 ms\n", plain)
        self.assertNotIn("Delivered · 20 ms", plain)  # Earlier replied message stays compact
        self.assertIn("Warning: Connection interrupted.\n", plain)
        self.assertIn("Connection restored.\n", plain)

        # Verify exact semantic classes: message content is ALWAYS normal foreground (""), never muted/dim.
        for expected_msg in ("Hello!", "Hello Mira!", "How are you?"):
            matched = [s for s, t in frags if expected_msg in t]
            self.assertTrue(matched, expected_msg)
            self.assertTrue(all(s == "" for s in matched), (expected_msg, matched))

        # Verify sender names use accent class:sender.
        self.assertTrue(any(s == "class:sender" and "You › " in t for s, t in frags))
        self.assertTrue(any(s == "class:sender" and "teammate › " in t for s, t in frags))

        # Verify system event semantic styles.
        self.assertTrue(any(s == "class:success" and "Connected to teammate." in t for s, t in frags))
        self.assertTrue(any(s == "class:success" and "Connection restored." in t for s, t in frags))
        self.assertTrue(any(s == "class:warn" and "Warning: Connection interrupted." in t for s, t in frags))
        self.assertTrue(any(s == "class:muted" and "Delivered · 34 ms" in t for s, t in frags))

        # Verify palette mappings respect terminal foreground and semantic colors.
        styles = layout._tui_style_dict(False)
        self.assertEqual(styles["sender"], "ansicyan bold")
        self.assertEqual(styles["success"], "ansigreen")
        self.assertEqual(styles["warn"], "ansiyellow")
        self.assertIn("ansired", styles["error"])
        self.assertEqual(styles["muted"], "ansibrightblack")
        self.assertEqual(styles["user.text"], "")

    def test_raven_markdown_and_restored_history_use_same_readable_format(self):
        entries = [
            render.ConversationEntry("message", "Hello!", sender="You"),
            render.ConversationEntry("message", "Hello Mira!\n\n- item one", sender="Raven", markdown=True,
                                     footer="0.40s total · 0.10s TTFT · 40.0 tok/s · 10 in · 5 out"),
        ]
        frags = render._format_conversation(entries, 80, _UNICODE_GLYPHS)
        plain = "".join(t for _, t in frags)
        self.assertIn("You › Hello!\nRaven › Hello Mira!\n", plain)
        self.assertIn("• item one", plain)
        # Neither user nor Raven prose uses muted/dim styling.
        for phrase in ("Hello!", "Hello Mira!", "item one"):
            matched = [s for s, t in frags if phrase in t]
            self.assertTrue(matched, phrase)
            self.assertTrue(all("muted" not in s and "dim" not in s for s in matched), (phrase, matched))
        # Performance metrics stay secondary text.
        self.assertTrue(any(s == "class:muted" and "40.0 tok/s" in t for s, t in frags))

    def test_delivery_states_stay_attached_to_relevant_messages_and_never_fake_success(self):
        entries = [
            render.ConversationEntry("message", "First", sender="You", delivery=("sending", "Sending...")),
            render.ConversationEntry("message", "Second", sender="You", delivery=("unconfirmed", "Warning: Delivery unconfirmed.")),
            render.ConversationEntry("message", "Third", sender="You", delivery=("failed", "Error: Failed to deliver to teammate. Peer is unreachable.")),
        ]
        frags = render._format_conversation(entries, 80, _UNICODE_GLYPHS)
        plain = "".join(t for _, t in frags)
        self.assertNotIn("Delivered", plain)
        self.assertIn("Sending...", plain)
        self.assertIn("Warning: Delivery unconfirmed.", plain)
        self.assertIn("Error: Failed to deliver to teammate. Peer is unreachable.", plain)
        self.assertTrue(any(s == "class:muted" and "Sending..." in t for s, t in frags))
        self.assertTrue(any(s == "class:warn" and "Warning: Delivery unconfirmed." in t for s, t in frags))
        self.assertTrue(any(s == "class:error" and "Error: Failed to deliver" in t for s, t in frags))

    def test_help_block_documents_simplified_commands_and_navigation_shortcuts(self):
        help_txt = "".join(t for _, t in render._format_help_block(_UNICODE_GLYPHS))
        for expected in ("/online", "/friends", "/offline", "/help", "Up/Down", "Ctrl+P/N", "Alt+Up/Down", "Switch recipient"):
            self.assertIn(expected, help_txt)
        self.assertNotIn("/talk", help_txt)
        self.assertNotIn("/leave", help_txt)
        # Every line fits cleanly inside an 80-column terminal.
        for line in help_txt.splitlines():
            self.assertLessEqual(len(line), 80, line)


class ComposerNavigationTests(unittest.TestCase):
    def setUp(self):
        try:
            _load_tui()
        except Exception as error:
            self.skipTest(str(error))

    def test_multiline_cursor_navigation_and_history_recall_preserve_draft(self):
        c = Composer()
        c.remember("first prompt")
        c.remember("second prompt")

        # Typing multiline text: move_cursor moves within lines without losing draft.
        c.select("alpha\nbeta")
        self.assertEqual(c.buffer.document.cursor_position_row, 1)
        c.move_cursor(-1)
        self.assertEqual(c.buffer.document.cursor_position_row, 0)
        c.move_cursor(-1)  # Stays at top row, never overwrites text
        self.assertEqual(c.buffer.text, "alpha\nbeta")
        c.move_cursor(1)
        self.assertEqual(c.buffer.document.cursor_position_row, 1)

        # Ctrl+P/N recall preserves in-progress draft and steps through history.
        c.recall(-1)
        self.assertEqual(c.buffer.text, "second prompt")
        c.recall(-1)
        self.assertEqual(c.buffer.text, "first prompt")
        c.recall(1)
        self.assertEqual(c.buffer.text, "second prompt")
        c.recall(1)
        self.assertEqual(c.buffer.text, "alpha\nbeta")


class PeerRoutingAndOnlineCommandTests(unittest.TestCase):
    def test_online_reuses_active_network_without_restarting_and_filters_recipients(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = Book(root, "Mira")
            self.addCleanup(book.db.close)
            k1, k2, k_pending, k_blocked = "a" * 64, "b" * 64, "c" * 64, "d" * 64
            book.set(k1, "teammate", "127.0.0.1:5001", "friend")
            book.set(k2, "Windows Raven", "127.0.0.1:5002", "friend")
            book.set(k_pending, "PendingUser", "127.0.0.1:5003", "pending")
            book.set(k_blocked, "BlockedUser", "", "blocked")

            fake_dir = {
                "requests": [], "legacy_pending": [(k_pending, "PendingUser")],
                "friends": [(k1, "teammate", "online", False), (k2, "Windows Raven", "online", False)],
                "nearby": [("e" * 64, "UnpairedDevice")],
                "discovery_active": True, "discovery_error": None,
            }

            class FakeNode:
                def __init__(self):
                    self.book = book
                    self.last_sent_rowid = {}
                def talk_directory(self, wait=0.45):
                    return fake_dir

            node = FakeNode()
            fake_net = Mock(id="1" * 64)
            fake_net.call.side_effect = lambda fn, **kw: fn(node)

            ui = Peers(None, self.fail)
            with (patch("raven.peers.console.interactive", return_value=True),
                  patch("raven.setup.peers.transport_available", return_value=True),
                  patch("raven.peers.console.peer_home", return_value=root),
                  patch("raven.peers.console.Network", return_value=fake_net) as net_cls):
                # First /online asks LAN or internet, then starts the network and opens peer selection.
                self.assertIn("How should Raven connect", ui.handle("/online"))
                menu1 = ui.handle("1")
                self.assertEqual(net_cls.call_count, 1)
                self.assertIn("Online on your LAN", menu1)
                self.assertIn("teammate", menu1)
                self.assertIn("Windows Raven", menu1)
                ui.handle("")  # Cancel selection

                # Second /online opens menu WITHOUT restarting Network!
                menu2 = ui.handle("/online")
                self.assertEqual(net_cls.call_count, 1)
                self.assertIn("teammate", menu2)
                ui.handle("")

                # Recipients list includes ONLY Raven + approved friends (no pending, blocked, or nearby!).
                recs = ui.recipients()
                self.assertEqual(recs, [(None, "Raven"), (k1, "teammate"), (k2, "Windows Raven")])

                # Compatibility aliases work through the same implementation.
                self.assertEqual(set(ALIASES), {"/talk", "/leave", "/invite", "/add"})
                self.assertEqual([c for c, _ in COMMANDS], ["/online", "/friends", "/offline"])
                talk_menu = ui.handle("/talk")
                self.assertEqual(net_cls.call_count, 1)
                self.assertIn("teammate", talk_menu)
                ui.handle("")

                # /offline shuts down cleanly and shrinks recipients back to [Raven].
                self.assertIn("Offline", ui.handle("/offline"))
                self.assertEqual(ui.recipients(), [(None, "Raven")])
                fake_net.close.assert_called_once()


class InteractiveTUIUnifiedTests(unittest.TestCase):
    def setUp(self):
        try:
            _load_tui()
        except Exception as error:
            self.skipTest(str(error))

    def test_recipient_switching_history_isolation_delivery_failures_and_no_llm_leakage(self):
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        k1, k2 = "a" * 64, "b" * 64

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            send_mode = {"k1": "ok", "k2": "ok"}
            sent_to_peers = []
            llm_prompts = []
            llm_contexts = []
            event_cb_holder = []

            from concurrent.futures import ThreadPoolExecutor
            net_exec = ThreadPoolExecutor(max_workers=1)
            self.addCleanup(net_exec.shutdown, wait=True)

            def _init_book():
                b = Book(root, "Mira")
                b.set(k1, "teammate", "127.0.0.1:5001", "friend")
                b.set(k2, "Windows Raven", "127.0.0.1:5002", "friend")
                b.record(k1, True, "Earlier hi")
                b.record(k1, False, "Earlier reply")
                b.record(k2, False, "Windows ready")
                return b

            book = net_exec.submit(_init_book).result()
            self.addCleanup(lambda: net_exec.submit(book.db.close).result())

            class FakeNode:
                def __init__(self):
                    self.book = book
                    self.last_sent_rowid = {}

                def link(self, key):
                    return {}

                def talk_directory(self, wait=0.45):
                    return {
                        "requests": [], "legacy_pending": [],
                        "friends": [(k1, "teammate", "online", False), (k2, "Windows Raven", "online", False)],
                        "nearby": [], "discovery_active": True, "discovery_error": None,
                    }

                async def send(self, key, text):
                    tag = "k1" if key == k1 else "k2"
                    sent_to_peers.append((key, text))
                    if send_mode[tag] == "fail":
                        raise ConnectionError("Peer is unreachable on the local network.")
                    if send_mode[tag] == "unconfirmed":
                        raise ConnectionError("Delivery unconfirmed.")
                    rowid = book.record(key, True, text)
                    self.last_sent_rowid[key] = rowid
                    return 34.0

            node = FakeNode()

            class FakeNet:
                id = "1" * 64
                def __init__(self, _home, _name, _notify, _host=None, *, on_event=None, **kw):
                    event_cb_holder.append(on_event)
                def call(self, fn, **kw):
                    import inspect, asyncio
                    def run():
                        res = fn(node)
                        return asyncio.run(res) if inspect.isawaitable(res) else res
                    return net_exec.submit(run).result()
                def close(self):
                    pass

            class Output(DummyOutput):
                def __init__(self):
                    self.written = []
                    self.cleared = 0
                def get_size(self):
                    return Size(rows=24, columns=80)
                def write(self, data):
                    self.written.append(data)
                def erase_screen(self):
                    self.cleared += 1

            output = Output()
            live_rows_latest = [""]
            events = {name: threading.Event() for name in (
                "ready", "raven1", "choice", "online_menu", "connected_k1", "sent_k1",
                "switched_k2", "switched_raven", "switched_k1_again",
                "k1_failed", "k1_unconfirmed", "k1_restored", "raven2", "offline_done",
            )}

            def observe(app):
                screen = app.renderer.last_rendered_screen
                if screen is None:
                    return
                rows = [
                    "".join(screen.data_buffer[y][x].char for x in range(80)).rstrip()
                    for y in range(screen.height)
                ]
                live = "\n".join(r for r in rows if r)
                live_rows_latest[0] = live
                emitted = "".join(output.written)
                if any(r.startswith("❯ Type a message...") for r in rows):
                    events["ready"].set()
                if "Raven reply 1" in emitted and "Ready" in live:
                    events["raven1"].set()
                if "How should Raven connect" in emitted:
                    events["choice"].set()
                if "1. teammate" in emitted and "Select:" in emitted:
                    events["online_menu"].set()
                if "To teammate ❯ Type a message..." in live and "Connected to teammate." in emitted:
                    events["connected_k1"].set()
                if "Delivered · 34 ms" in emitted and "You › How are you?" in emitted and "Ready" in live:
                    events["sent_k1"].set()
                if "To Windows Raven ❯ Type a message..." in live and "Windows Raven › Windows ready" in emitted:
                    events["switched_k2"].set()
                if events["switched_k2"].is_set() and "To Raven ❯ Type a message..." in live:
                    events["switched_raven"].set()
                if events["switched_raven"].is_set() and "To teammate ❯ Type a message..." in live:
                    events["switched_k1_again"].set()
                if "Error: Failed to deliver to teammate" in emitted and "Ready" in live:
                    events["k1_failed"].set()
                if "Warning: Delivery unconfirmed." in emitted and "Ready" in live:
                    events["k1_unconfirmed"].set()
                if "Connection restored." in emitted and "Ready" in live:
                    events["k1_restored"].set()
                if "Raven reply 2" in emitted and "Ready" in live:
                    events["raven2"].set()
                if "Offline. Peer networking" in emitted and any(r.startswith("❯ Type a message...") for r in rows):
                    events["offline_done"].set()

            def app_factory(*args, **kwargs):
                app = Application(*args, **kwargs)
                app.after_render += observe
                return app

            def fake_stream(port, alias, prompt, *, on_text=None, context=None, **kw):
                llm_prompts.append(prompt)
                if context is not None:
                    llm_contexts.append([(t.user, t.assistant) for t in context.turns])
                reply = f"Raven reply {len(llm_prompts)}"
                if on_text:
                    on_text(reply)
                return turn.Reply(reply, "stop", 15, 5, 45.0)

            child = Mock()
            child.poll.return_value = None
            errors = []

            with create_pipe_input() as pipe:
                def driver():
                    try:
                        # 1 & 2: Initial offline Raven prompt & placeholder (no recipient label, switching disabled)
                        self.assertTrue(events["ready"].wait(4), "initial offline Raven prompt")
                        self.assertNotIn("To Raven ❯", live_rows_latest[0])
                        self.assertNotIn("Ask Raven anything", live_rows_latest[0])
                        pipe.send_bytes(b"\x1b[B")  # Down while offline stays disabled
                        time.sleep(0.05)
                        self.assertNotIn("To Raven ❯", live_rows_latest[0])

                        # Personal Raven turn 1
                        pipe.send_text("Hello Raven\r")
                        self.assertTrue(events["raven1"].wait(4), "raven turn 1")

                        # 16: /online discovers and connects to teammate
                        pipe.send_text("/online\r")
                        self.assertTrue(events["choice"].wait(4), "/online network choice")
                        pipe.send_text("1\r")
                        self.assertTrue(events["online_menu"].wait(4), "/online menu")
                        pipe.send_text("1\r")
                        self.assertTrue(events["connected_k1"].wait(4), "connected teammate")

                        # 8: Outgoing peer message appears immediately + confirmed delivery
                        pipe.send_text("How are you?\r")
                        self.assertTrue(events["sent_k1"].wait(4), "sent to k1")

                        # 5: Typing text prevents Up/Down from switching recipient!
                        pipe.send_text("draft text")
                        time.sleep(0.05)
                        pipe.send_bytes(b"\x1b[B")  # Down while composing
                        time.sleep(0.05)
                        self.assertIn("To teammate ❯ draft text", live_rows_latest[0])
                        pipe.send_bytes(b"\x03")  # Clear draft
                        time.sleep(0.05)

                        # 3 & 4: Cyclic Down switching: teammate -> Windows Raven -> Raven -> teammate
                        pipe.send_bytes(b"\x1b[B")  # -> Windows Raven
                        self.assertTrue(events["switched_k2"].wait(4), "switch to Windows Raven")

                        # 14: Incoming message from teammate while on Windows Raven NEVER switches recipient!
                        rid = net_exec.submit(book.record, k1, False, "Ping from teammate").result()
                        event_cb_holder[0](("message", k1, "teammate", "Ping from teammate", rid))
                        time.sleep(0.15)
                        self.assertIn("To Windows Raven ❯", live_rows_latest[0])

                        pipe.send_bytes(b"\x1b[B")  # -> Raven
                        self.assertTrue(events["switched_raven"].wait(4), "switch back to Raven")

                        # 4: Cyclic Up switching (opposite direction): Raven -> Windows Raven -> teammate
                        pipe.send_bytes(b"\x1b[A")  # -> Windows Raven
                        time.sleep(0.1)
                        self.assertIn("To Windows Raven ❯", live_rows_latest[0])
                        pipe.send_bytes(b"\x1b[A")  # -> teammate
                        self.assertTrue(events["switched_k1_again"].wait(4), "switch back to k1")
                        # Switching recipients must NEVER trigger an LLM call!
                        self.assertEqual(len(llm_prompts), 1)

                        # 13: Delivery failure when teammate disconnects, unconfirmed, then restored!
                        send_mode["k1"] = "fail"
                        pipe.send_text("Offline check\r")
                        self.assertTrue(events["k1_failed"].wait(4), "failed delivery")
                        self.assertEqual(len(llm_prompts), 1)  # NEVER sent to Raven!

                        send_mode["k1"] = "unconfirmed"
                        pipe.send_text("Unconfirmed check\r")
                        self.assertTrue(events["k1_unconfirmed"].wait(4), "unconfirmed delivery")

                        send_mode["k1"] = "ok"
                        pipe.send_text("Back online!\r")
                        self.assertTrue(events["k1_restored"].wait(4), "restored delivery")

                        # Switch back to Raven with Up -> check LLM context has ZERO peer leakage!
                        pipe.send_bytes(b"\x1b[A")  # -> Raven
                        time.sleep(0.1)
                        pipe.send_text("Second Raven question\r")
                        self.assertTrue(events["raven2"].wait(4), "raven turn 2")

                        # 16: /offline disables networking and stays on Raven
                        pipe.send_text("/offline\r")
                        self.assertTrue(events["offline_done"].wait(4), "/offline")
                        pipe.send_text("/exit\r")
                    except Exception as exc:
                        errors.append(exc)
                        pipe.send_bytes(b"\x03\x03")

                t = threading.Thread(target=driver, daemon=True)
                t.start()
                with (create_app_session(input=pipe, output=output),
                      patch("prompt_toolkit.application.Application", side_effect=app_factory),
                      patch("raven.peers.console.interactive", return_value=True),
                      patch("raven.setup.peers.transport_available", return_value=True),
                      patch("raven.peers.console.peer_home", return_value=root),
                      patch("raven.peers.console.Network", side_effect=FakeNet),
                      patch("raven.agent.loop.stream_chat", side_effect=fake_stream)):
                    code = tui_app._tui(12345, "local", child, "TestModel", max_tokens=256)
                t.join(3)

            self.assertFalse(errors, f"Interactive TUI errors: {errors}")
            self.assertEqual(code, 0)
            # 15: LLM only saw personal Raven turns, NEVER peer messages or system events!
            self.assertEqual(llm_prompts, ["Hello Raven", "Second Raven question"])
            self.assertEqual(llm_contexts, [[], [("Hello Raven", "Raven reply 1")]])
            # 10: Check no duplicate messages in final teammate render after switching!
            all_out = "".join(output.written)
            self.assertIn("teammate › Ping from teammate", all_out)
            # Verify teammate's restored conversation did not duplicate "Earlier hi" within a single redraw.
            last_k1_block = all_out.split("Connected to teammate.")[-1]
            self.assertEqual(last_k1_block.count("You › How are you?"), 1)
            self.assertEqual(last_k1_block.count("teammate › Ping from teammate"), 1)

    def test_real_80x24_pty_interactive_tui_layout_and_ansi_colors(self):
        """Real 80x24 PTY end-to-end test verifying layout, recipient switching, and non-dimmed ANSI output."""
        if os.name != "posix":
            self.skipTest("PTY test requires POSIX")
        driver = r"""
import asyncio, inspect, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
from raven.chat import turn
from raven.peers.store import Book
from raven.tui.app import _tui

tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
net_exec = ThreadPoolExecutor(max_workers=1)
k1, k2 = "a" * 64, "b" * 64
def _init():
    b = Book(root, "Mira")
    b.set(k1, "teammate", "127.0.0.1:5001", "friend")
    b.set(k2, "Windows Raven", "127.0.0.1:5002", "friend")
    b.record(k1, True, "Hello!")
    b.record(k1, False, "Hello Mira!")
    return b
book = net_exec.submit(_init).result()

class FakeNode:
    def __init__(self):
        self.book = book
        self.last_sent_rowid = {}
    def link(self, key):
        return {}
    def talk_directory(self, wait=0.45):
        return {"requests": [], "legacy_pending": [],
                "friends": [(k1, "teammate", "online", False), (k2, "Windows Raven", "online", False)],
                "nearby": [], "discovery_active": True, "discovery_error": None}
    async def send(self, key, text):
        self.last_sent_rowid[key] = book.record(key, True, text)
        return 34.0

node = FakeNode()
class FakeNet:
    id = "1" * 64
    def __init__(self, *a, **kw): pass
    def call(self, fn, **kw):
        def run():
            res = fn(node)
            return asyncio.run(res) if inspect.isawaitable(res) else res
        return net_exec.submit(run).result()
    def close(self): pass

def fake_stream(port, alias, prompt, *, on_text=None, **kw):
    if on_text: on_text("Hello Mira!")
    return turn.Reply("Hello Mira!", "stop", 18, 4, 48.2)

child = Mock(); child.poll.return_value = None
with (patch("raven.peers.console.interactive", return_value=True),
      patch("raven.setup.peers.transport_available", return_value=True),
      patch("raven.peers.console.peer_home", return_value=root),
      patch("raven.peers.console.Network", side_effect=FakeNet),
      patch("raven.agent.loop.stream_chat", side_effect=fake_stream)):
    code = _tui(12345, "local", child, "Qwen3.5-4B-Q4_K_M.gguf", max_tokens=256)
net_exec.submit(book.db.close).result(); net_exec.shutdown(wait=True); tmp.cleanup()
raise SystemExit(code)
"""
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        env = dict(os.environ)
        env["TERM"] = "xterm-256color"
        env.pop("NO_COLOR", None)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", driver],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env, stdin=slave, stdout=slave, stderr=slave,
        )
        os.close(slave)
        transcript = bytearray()

        def expect(visible, send=b"", *, ready=False):
            # Wait for the next screen, even when startup takes longer under load.
            start = len(transcript)
            if send:
                os.write(master, send)
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and proc.poll() is None:
                if not select.select([master], [], [], 0.1)[0]:
                    continue
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                transcript.extend(chunk)
                if b"\x1b[6n" in chunk:
                    os.write(master, b"\x1b[12;1R")
                screen = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", transcript[start:])
                _, matched, after = screen.partition(visible.encode())
                if matched and (not ready or b"Ready" in after):
                    return
            self.fail(f"Expected {visible!r}. Last output {transcript[-1500:].decode(errors='replace')!r}")

        try:
            expect("❯ Type a message...", ready=True)
            expect("◆ Hello Mira!", b"Hello!\r", ready=True)
            expect("Select 1 or 2", b"/online\r")
            expect("Select:", b"1\r")
            expect("Connected to teammate.", b"1\r", ready=True)
            expect("Delivered · 34 ms", b"How are you?\r", ready=True)
            expect("To Windows Raven ❯ Type a message...", b"\x1b[B")
            expect("To Raven ❯ Type a message...", b"\x1b[B")
            expect("To Windows Raven ❯ Type a message...", b"\x1b[A")
            expect("To teammate ❯ Type a message...", b"\x1b[A")
            expect("Offline. Peer networking", b"/offline\r", ready=True)
            os.write(master, b"/exit\r")
            rc = proc.wait(5)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)

        self.assertEqual(rc, 0)
        raw = transcript.decode("utf-8", errors="replace")
        plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw)
        # Offline startup & restored offline presentation
        self.assertIn("❯ Type a message...", plain)
        self.assertIn("❯ Hello!", plain)
        self.assertIn("◆ Hello Mira!", plain)
        # Subtle gray background applied to offline user message (xterm-256 index 237)
        self.assertIn("48;5;237", raw)
        # Online presentation
        self.assertIn("To Raven ❯ Type a message...", plain)
        self.assertIn("To teammate ❯ Type a message...", plain)
        self.assertIn("To Windows Raven ❯ Type a message...", plain)
        self.assertNotIn("Ask Raven anything", plain)
        self.assertIn("You › Hello!", plain)
        self.assertIn("Raven › Hello Mira!", plain)
        self.assertIn("teammate › Hello Mira!", plain)
        self.assertIn("You › How are you?", plain)
        self.assertIn("Delivered · 34 ms", plain)
        self.assertIn("Connected to teammate.", plain)
        self.assertIn("Offline. Peer networking", plain)
        # Verify message content is NOT preceded by SGR 90 (dim/brightblack) or SGR 2 (dim).
        self.assertNotRegex(raw, r"\x1b\[[0-9;]*(?:90|2)[0-9;]*mHello Mira!")
        self.assertNotRegex(raw, r"\x1b\[[0-9;]*(?:90|2)[0-9;]*mHow are you\?")

    @unittest.skipUnless(importlib.util.find_spec("iroh"), "Install optional peer requirements")
    def test_real_iroh_80x24_tui_messaging_switching_and_disconnect(self):
        """Real two-process Iroh QUIC transport + real 80x24 prompt_toolkit TUI over PTY."""
        if os.name != "posix":
            self.skipTest("PTY test requires POSIX")
        from raven.peers.network import Network

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            alice_dir, bob_dir = root / "alice", root / "bob"
            bob_msgs = []
            # Create Alice's identity & pair with Bob in separate short-lived setup before starting Bob's Network.
            setup_script = (
                "import asyncio, json, sys; from pathlib import Path; from raven.peers.node import Node\n"
                "async def main():\n"
                "    a = Node(Path(sys.argv[1]), 'Mira', discovery_port=0)\n"
                "    await a.start('127.0.0.1')\n"
                "    print(json.dumps({'id': a.id, 'inv': a.invite()}), flush=True)\n"
                "    peer_id = (await asyncio.to_thread(sys.stdin.readline)).strip()\n"
                "    session = await a.pairing.wait_incoming_for(peer_id, timeout=10)\n"
                "    assert (await a.confirm_pair(session.session_id, True))[0] == 'connected'\n"
                "    await asyncio.to_thread(sys.stdin.readline)  # Bob has the final confirmation.\n"
                "    await a.close()\n"
                "asyncio.run(main())\n"
            )
            bob_net = Network(bob_dir, "teammate", bob_msgs.append, "127.0.0.1", discovery_port=0)
            self.addCleanup(lambda: bob_net.close() if bob_net.thread.is_alive() else None)
            with subprocess.Popen(
                [sys.executable, "-B", "-c", setup_script, str(alice_dir)],
                cwd=str(Path(__file__).resolve().parents[1]),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as setup_proc:
                try:
                    import json
                    info = json.loads(setup_proc.stdout.readline())
                    setup_proc.stdin.write(bob_net.id + "\n")
                    setup_proc.stdin.flush()
                    session = bob_net.call(lambda n: n.add(info["inv"]))
                    status = bob_net.call(lambda n: n.confirm_pair(session.session_id, True), timeout=20)
                    self.assertEqual(status[0], "connected")
                    setup_proc.stdin.write("done\n")
                    setup_proc.stdin.flush()
                    self.assertEqual(setup_proc.wait(10), 0, setup_proc.stderr.read())
                finally:
                    if setup_proc.poll() is None:
                        setup_proc.kill()
                        setup_proc.wait()

            # Now launch Alice's real 80x24 TUI in an independent PTY child process.
            alice_driver = r"""
import sys
from pathlib import Path
from unittest.mock import patch
from raven.tui.app import _tui
with (patch("raven.peers.console.interactive", return_value=True),
      patch("raven.setup.peers.transport_available", return_value=True),
      patch("raven.peers.console.peer_home", return_value=Path(sys.argv[1]))):
    raise SystemExit(_tui(None, None, None, "No local AI model", max_tokens=256))
"""
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            env = dict(os.environ)
            env["TERM"] = "xterm-256color"
            env.pop("NO_COLOR", None)
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", alice_driver, str(alice_dir)],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env, stdin=slave, stdout=slave, stderr=slave,
            )
            os.close(slave)
            raw_chunks = []

            def drain(seconds, wait_for=None, start_idx=0):
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    if proc.poll() is not None:
                        break
                    if select.select([master], [], [], 0.05)[0]:
                        try:
                            chunk = os.read(master, 65536)
                            if not chunk:
                                break
                            if b"\x1b[6n" in chunk:
                                os.write(master, b"\x1b[12;1R")
                            raw_chunks.append(chunk.decode("utf-8", errors="replace"))
                            if wait_for:
                                plain_now = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks[start_idx:]))
                                if wait_for in plain_now:
                                    return True
                        except OSError:
                            break
                return False

            try:
                self.assertTrue(drain(6.0, "❯ Type a message..."), "".join(raw_chunks)[-600:])
                startup_plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks))
                self.assertNotIn("To Raven ❯", startup_plain)
                os.write(master, b"/online 127.0.0.1\r")
                self.assertTrue(drain(6.0, "Select:"), "".join(raw_chunks)[-600:])
                os.write(master, b"1\r")
                self.assertTrue(drain(4.0, "Connected to teammate."), "".join(raw_chunks)[-600:])

                # Real Iroh send Alice -> Bob, then Bob -> Alice!
                os.write(master, b"Hello teammate\r")
                self.assertTrue(drain(6.0, "Delivered · "), "".join(raw_chunks)[-600:])
                bob_net.call(lambda n: n.send(info["id"], "Hello Mira!"))
                self.assertTrue(drain(6.0, "teammate › Hello Mira!"), "".join(raw_chunks)[-600:])

                # Up/Down recipient switching on empty prompt: teammate -> Raven -> teammate
                mark = len(raw_chunks)
                os.write(master, b"\x1b[A")
                self.assertTrue(drain(3.0, "To Raven ❯ Type a message...", mark), "".join(raw_chunks[mark:])[-600:])
                mark = len(raw_chunks)
                os.write(master, b"\x1b[B")
                self.assertTrue(drain(3.0, "To teammate ❯ Type a message...", mark), "".join(raw_chunks[mark:])[-600:])

                # Disconnect Bob, then Alice sends a message -> clear delivery failure, NEVER Delivered!
                bob_net.close()
                mark = len(raw_chunks)
                os.write(master, b"After disconnect\r")
                self.assertTrue(drain(10.0, "Error: Failed to deliver to teammate", mark), "".join(raw_chunks[mark:])[-600:])
                after_disconnect_plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks[mark:]))
                self.assertNotIn("Delivered · ", after_disconnect_plain)
                self.assertIn("Warning: Connection interrupted.", after_disconnect_plain)

                mark = len(raw_chunks)
                os.write(master, b"/offline\r")
                self.assertTrue(drain(4.0, "Offline.", mark), "".join(raw_chunks[mark:])[-600:])
                after_offline_plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks[mark:]))
                self.assertIn("❯ Type a message...", after_offline_plain)
                self.assertNotIn("To Raven ❯", after_offline_plain)
                os.write(master, b"/exit\r")
                drain(2.0)
                rc = proc.wait(5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                os.close(master)

            self.assertEqual(rc, 0)
            plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks))
            self.assertIn("You › Hello teammate", plain)
            self.assertIn("teammate › Hello Mira!", plain)
            self.assertIn("You › After disconnect", plain)


class AdaptivePresentationTests(unittest.TestCase):
    def setUp(self):
        try:
            _load_tui()
        except Exception as error:
            self.skipTest(str(error))

    def test_offline_rendering_width_wrapping_multiline_markdown_and_system_distinction(self):
        entries = [
            render.ConversationEntry("message", "hello", sender="You"),
            render.ConversationEntry(
                "message", "Hello! How can I help you today?", sender="Raven", markdown=True,
                footer="1.89s total · 1.50s TTFT · 23.0 tok/s",
            ),
            render.ConversationEntry("message", "line one\n\nline three with wrapping words " + "alpha " * 14, sender="You"),
            render.ConversationEntry(
                "message", "Sure:\n\n```python\nprint(1)\n```\n\n- bullet", sender="Raven", markdown=True,
                footer="1.85s total · 0.22s TTFT · 24.0 tok/s",
            ),
            render.ConversationEntry("event", "Warning: [Cancelled]", level="warn"),
            render.ConversationEntry("event", "Error: Network failed.", level="error"),
            render.ConversationEntry("event", "Model switched.", level="success"),
        ]

        for width in (40, 80, 120):
            with self.subTest(width=width):
                frags = render._format_conversation(entries, width, _UNICODE_GLYPHS, online=False)
                plain = "".join(t for _, t in frags)
                # No You/Raven labels in offline presentation
                self.assertNotIn("You ›", plain)
                self.assertNotIn("Raven ›", plain)
                self.assertIn("❯ hello", plain)
                self.assertIn("◆ Hello! How can I help you today?", plain)
                self.assertIn("1.89s total · 1.50s TTFT · 23.0 tok/s", plain)
                self.assertIn("╭─ python", plain)
                self.assertIn("• bullet", plain)

                # Every offline user message line uses user.bg / user.bg.glyph and spans exact full width
                user_frags = [(s, t) for s, t in frags if s in ("class:user.bg", "class:user.bg.glyph")]
                self.assertTrue(user_frags)
                # Reconstruct visual lines containing user.bg spans and verify exact display width
                cur_line = []
                user_lines = []
                for style, text in frags:
                    parts = text.split("\n")
                    for idx, part in enumerate(parts):
                        if part:
                            cur_line.append((style, part))
                        if idx < len(parts) - 1:
                            if any(s in ("class:user.bg", "class:user.bg.glyph") for s, _ in cur_line):
                                user_lines.append(cur_line)
                            cur_line = []
                self.assertGreaterEqual(len(user_lines), 4)
                for uline in user_lines:
                    self.assertTrue(all(s in ("class:user.bg", "class:user.bg.glyph") for s, _ in uline), uline)
                    line_w = sum(layout._display_width(t) for _, t in uline)
                    self.assertEqual(line_w, width, (width, uline))

                # Raven responses and system events NEVER carry user.bg gray background
                for phrase in ("Hello! How can I help you today?", "bullet", "Warning: [Cancelled]", "Error: Network failed.", "Model switched."):
                    matched = [s for s, t in frags if phrase in t]
                    self.assertTrue(matched, phrase)
                    self.assertTrue(all("user.bg" not in s for s in matched), (phrase, matched))
                self.assertTrue(any(s == "class:assistant.glyph" and "◆ " in t for s, t in frags))
                self.assertTrue(any(s == "class:warn" and "Warning: [Cancelled]" in t for s, t in frags))
                self.assertTrue(any(s == "class:error" and "Error: Network failed." in t for s, t in frags))
                self.assertTrue(any(s == "class:success" and "Model switched." in t for s, t in frags))
                self.assertTrue(any(s == "class:muted" and "23.0 tok/s" in t for s, t in frags))

        # CJK wide characters pad to exact width without overflowing
        cjk_frags = render._format_user_turn("你好世界" * 15, 60, _UNICODE_GLYPHS, online=False)
        for line_text in "".join(t for _, t in cjk_frags).split("\n"):
            if line_text:
                self.assertEqual(layout._display_width(line_text), 60)

        # ASCII fallback uses '>' and '*' cleanly
        ascii_user = "".join(t for _, t in render._format_user_turn("hi", 40, _ASCII_GLYPHS, online=False))
        ascii_ai = "".join(t for _, t in render._format_message("Raven", "hello", 40, _ASCII_GLYPHS, markdown=True, online=False))
        self.assertTrue(ascii_user.startswith("> hi"))
        self.assertTrue(ascii_ai.startswith("* hello"))

        # Online mode NEVER adds user.bg gray background
        online_frags = render._format_conversation(entries[:2], 80, _UNICODE_GLYPHS, online=True)
        self.assertFalse(any("user.bg" in s for s, _ in online_frags))

    def test_theme_background_detection_for_dark_and_light_terminals(self):
        # COLORFGBG parsing
        self.assertTrue(layout._parse_colorfgbg("0;15"))
        self.assertTrue(layout._parse_colorfgbg("0;default;7"))
        self.assertFalse(layout._parse_colorfgbg("15;0"))
        self.assertFalse(layout._parse_colorfgbg("7;8"))
        self.assertIsNone(layout._parse_colorfgbg(""))

        # OSC 11 RGB luminance parsing (16-bit and 8-bit channels)
        self.assertTrue(layout._parse_osc11_light(b"\x1b]11;rgb:ffff/ffff/ffff\x07"))
        self.assertTrue(layout._parse_osc11_light(b"\x1b]11;rgb:fdfd/f6f6/e3e3\x1b\\"))  # Solarized Light
        self.assertFalse(layout._parse_osc11_light(b"\x1b]11;rgb:1e1e/1e1e/1e1e\x07"))
        self.assertFalse(layout._parse_osc11_light(b"\x1b]11;rgb:00/00/00\x07"))
        self.assertIsNone(layout._parse_osc11_light(b"no osc"))

        # Styles preserve normal terminal foreground ('default') and existing cyan accent
        dark_styles = layout._tui_style_dict(False, light_bg=False)
        light_styles = layout._tui_style_dict(False, light_bg=True)
        self.assertEqual(dark_styles["user.bg"], "default bg:#3a3a3a")
        self.assertEqual(dark_styles["user.bg.glyph"], "ansicyan bold bg:#3a3a3a")
        self.assertEqual(light_styles["user.bg"], "default bg:#e4e4e4")
        self.assertEqual(light_styles["user.bg.glyph"], "ansicyan bold bg:#e4e4e4")
        self.assertEqual(layout._tui_style_dict(True, light_bg=True), {})

        # Real PTY auto-detects light terminal theme via OSC 11 and emits light gray bg (xterm-256 253)
        if os.name == "posix":
            driver = r"""
from unittest.mock import Mock, patch
from raven.chat import turn
from raven.tui.app import _tui
def fake_stream(port, alias, prompt, *, on_text=None, **kw):
    if on_text: on_text("Hi!")
    return turn.Reply("Hi!", "stop", 5, 2, 30.0)
child = Mock(); child.poll.return_value = None
with patch("raven.agent.loop.stream_chat", side_effect=fake_stream):
    raise SystemExit(_tui(12345, "local", child, "TestModel", max_tokens=64))
"""
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            env = dict(os.environ, TERM="xterm-256color")
            env.pop("NO_COLOR", None)
            env.pop("COLORFGBG", None)
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", driver],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env, stdin=slave, stdout=slave, stderr=slave,
            )
            os.close(slave)
            raw_chunks = []
            try:
                end = time.monotonic() + 6.0
                sent_msg = False
                sent_exit = False
                while time.monotonic() < end and proc.poll() is None:
                    if select.select([master], [], [], 0.05)[0]:
                        try:
                            chunk = os.read(master, 65536)
                        except OSError:  # Linux raises EIO once the child closes the PTY
                            break
                        if not chunk:
                            break
                        if b"\x1b]11;?" in chunk:
                            os.write(master, b"\x1b]11;rgb:ffff/ffff/ffff\x07\x1b[?1;2c")
                        if b"\x1b[6n" in chunk:
                            os.write(master, b"\x1b[12;1R")
                        raw_chunks.append(chunk.decode("utf-8", errors="replace"))
                        plain_so_far = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", "".join(raw_chunks))
                        if not sent_msg and "❯ Type a message..." in plain_so_far:
                            sent_msg = True
                            os.write(master, b"light theme hi\r")
                        elif sent_msg and not sent_exit and "30.0 tok/s" in plain_so_far:
                            sent_exit = True
                            time.sleep(0.05)
                            os.write(master, b"/exit\r")
                rc = proc.wait(5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                os.close(master)
            self.assertEqual(rc, 0)
            raw = "".join(raw_chunks)
            self.assertIn("48;5;253", raw)
            self.assertNotIn("48;5;237", raw)

    def test_failed_and_cancelled_online_activation_retains_offline_presentation(self):
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transport_ok = [False]

            class Output(DummyOutput):
                def __init__(self):
                    self.written = []
                def get_size(self):
                    return Size(rows=24, columns=80)
                def write(self, data):
                    self.written.append(data)

            output = Output()
            live_rows = [""]
            ev = {k: threading.Event() for k in (
                "ready", "turn1", "install_ask", "install_declined",
                "name_ask", "name_cancelled", "net_failed", "turn2",
            )}

            def observe(app):
                screen = app.renderer.last_rendered_screen
                if screen is None:
                    return
                rows = ["".join(screen.data_buffer[y][x].char for x in range(80)).rstrip() for y in range(screen.height)]
                live = "\n".join(r for r in rows if r)
                live_rows[0] = live
                emitted = "".join(output.written)
                if any(r.startswith("❯ Type a message...") for r in rows):
                    ev["ready"].set()
                if "Reply 1" in emitted and "Ready" in live:
                    ev["turn1"].set()
                if "Install verified Iroh" in emitted and "Ready" in live:
                    ev["install_ask"].set()
                if "Offline. Nothing installed." in emitted and "Ready" in live:
                    ev["install_declined"].set()
                if "Choose your display name" in emitted and "Ready" in live:
                    ev["name_ask"].set()
                if "Cancelled. Offline." in emitted and "Ready" in live:
                    ev["name_cancelled"].set()
                if "Could not start Iroh" in emitted and "Ready" in live:
                    ev["net_failed"].set()
                if "Reply 2" in emitted and "Ready" in live:
                    ev["turn2"].set()

            def app_factory(*args, **kwargs):
                app = Application(*args, **kwargs)
                app.after_render += observe
                return app

            calls = []
            def fake_stream(port, alias, prompt, *, on_text=None, **kw):
                calls.append(prompt)
                reply = f"Reply {len(calls)}"
                if on_text:
                    on_text(reply)
                return turn.Reply(reply, "stop", 10, 4, 40.0)

            child = Mock()
            child.poll.return_value = None
            errors = []

            with create_pipe_input() as pipe:
                def driver():
                    try:
                        self.assertTrue(ev["ready"].wait(4), "offline startup")
                        pipe.send_text("hello\r")
                        self.assertTrue(ev["turn1"].wait(4), "turn 1")

                        # 1. Decline missing Iroh install -> retains offline presentation
                        pipe.send_text("/online\r")
                        self.assertTrue(ev["install_ask"].wait(4), "install prompt")
                        pipe.send_text("n\r")
                        self.assertTrue(ev["install_declined"].wait(4), "install declined")
                        self.assertNotIn("To Raven ❯", live_rows[0])

                        # 2. Cancel display name prompt -> retains offline presentation
                        transport_ok[0] = True
                        pipe.send_text("/online\r")
                        time.sleep(0.1)
                        pipe.send_text("1\r")
                        self.assertTrue(ev["name_ask"].wait(4), "name prompt")
                        pipe.send_text("\r")
                        self.assertTrue(ev["name_cancelled"].wait(4), "name cancelled")
                        self.assertNotIn("To Raven ❯", live_rows[0])

                        # 3. Network startup failure -> retains offline presentation
                        pipe.send_text("/online\r")
                        time.sleep(0.1)
                        pipe.send_text("1\r")
                        time.sleep(0.1)
                        pipe.send_text("Mira\r")
                        self.assertTrue(ev["net_failed"].wait(4), "network failed")
                        self.assertNotIn("To Raven ❯", live_rows[0])

                        # Subsequent message still uses minimal offline format
                        pipe.send_text("still offline\r")
                        self.assertTrue(ev["turn2"].wait(4), "turn 2")
                        pipe.send_text("/exit\r")
                    except Exception as exc:
                        errors.append(exc)
                        pipe.send_bytes(b"\x03\x03")

                t = threading.Thread(target=driver, daemon=True)
                t.start()
                with (create_app_session(input=pipe, output=output),
                      patch("prompt_toolkit.application.Application", side_effect=app_factory),
                      patch("raven.peers.console.interactive", return_value=True),
                      patch("raven.setup.peers.transport_available", side_effect=lambda: transport_ok[0]),
                      patch("raven.peers.console.peer_home", return_value=root),
                      patch("raven.peers.console.Network", side_effect=OSError("port unavailable")),
                      patch("raven.agent.loop.stream_chat", side_effect=fake_stream)):
                    code = tui_app._tui(12345, "local", child, "TestModel", max_tokens=128)
                t.join(3)

            self.assertFalse(errors, f"Failed/cancelled online errors: {errors}")
            self.assertEqual(code, 0)
            emitted = "".join(output.written)
            self.assertIn("❯ hello", emitted)
            self.assertIn("◆ Reply 1", emitted)
            self.assertIn("❯ still offline", emitted)
            self.assertIn("◆ Reply 2", emitted)
            self.assertNotIn("You ›", emitted)
            self.assertNotIn("Raven ›", emitted)

    def test_repeated_mode_transitions_and_resize_preserve_history_without_loss(self):
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = Book(root, "Mira")
            self.addCleanup(book.db.close)

            class FakeNode:
                def __init__(self):
                    self.book = book
                    self.last_sent_rowid = {}
                def talk_directory(self, wait=0.45):
                    return {"requests": [], "legacy_pending": [], "friends": [], "nearby": [],
                            "discovery_active": True, "discovery_error": None}

            node = FakeNode()
            class FakeNet:
                id = "1" * 64
                def __init__(self, *a, **kw):
                    pass
                def call(self, fn, **kw):
                    return fn(node)
                def close(self):
                    pass

            size_box = [Size(rows=24, columns=80)]
            class Output(DummyOutput):
                def __init__(self):
                    self.written = []
                    self.frames = [[]]
                def get_size(self):
                    return size_box[0]
                def write(self, data):
                    self.written.append(data)
                    self.frames[-1].append(data)
                def erase_screen(self):
                    self.frames.append([])

            output = Output()
            ev = {k: threading.Event() for k in (
                "ready", "t1", "online1", "t2", "offline1", "online2", "offline2", "t3",
            )}

            def observe(app):
                screen = app.renderer.last_rendered_screen
                if screen is None:
                    return
                cols = size_box[0].columns
                rows = ["".join(screen.data_buffer[y][x].char for x in range(cols)).rstrip() for y in range(screen.height)]
                live = "\n".join(r for r in rows if r)
                emitted = "".join(output.written)
                if any(r.startswith("❯ Type a message...") for r in rows):
                    ev["ready"].set()
                if "Answer 1" in emitted and "Ready" in live:
                    ev["t1"].set()
                if ev["t1"].is_set() and "To Raven ❯ Type a message..." in live and "Online on your LAN." in emitted:
                    ev["online1"].set()
                if "Answer 2" in emitted and "Ready" in live:
                    ev["t2"].set()
                if ev["t2"].is_set() and emitted.count("Offline. Peer networking") >= 1 and any(r.startswith("❯ Type a message...") for r in rows):
                    ev["offline1"].set()
                if ev["offline1"].is_set() and "To Raven ❯ Type a message..." in live:
                    ev["online2"].set()
                if ev["online2"].is_set() and emitted.count("Offline. Peer networking") >= 2 and any(r.startswith("❯ Type a message...") for r in rows):
                    ev["offline2"].set()
                if "Answer 3" in emitted and "Ready" in live:
                    ev["t3"].set()

            def app_factory(*args, **kwargs):
                app = Application(*args, **kwargs)
                app.after_render += observe
                return app

            prompts, contexts = [], []
            def fake_stream(port, alias, prompt, *, on_text=None, context=None, **kw):
                prompts.append(prompt)
                if context is not None:
                    contexts.append([(t.user, t.assistant) for t in context.turns])
                ans = f"Answer {len(prompts)}"
                if on_text:
                    on_text(ans)
                return turn.Reply(ans, "stop", 10, 4, 35.0)

            child = Mock()
            child.poll.return_value = None
            errors = []

            with create_pipe_input() as pipe:
                def driver():
                    try:
                        self.assertTrue(ev["ready"].wait(4), "offline ready")
                        pipe.send_text("Turn one\r")
                        self.assertTrue(ev["t1"].wait(4), "turn 1")

                        # Transition 1: offline -> online (even with 0 friends found, switches to online!)
                        pipe.send_text("/online\r")
                        time.sleep(0.1)
                        pipe.send_text("1\r")
                        self.assertTrue(ev["online1"].wait(4), "online 1")
                        # Personal Raven while online retains online presentation
                        pipe.send_text("Turn two\r")
                        self.assertTrue(ev["t2"].wait(4), "turn 2")

                        # Resize terminal to 60x20 and return offline
                        size_box[0] = Size(rows=20, columns=60)
                        pipe.send_text("/offline\r")
                        self.assertTrue(ev["offline1"].wait(4), "offline 1")

                        # Repeated transition: online -> resize 100x30 -> offline -> turn 3
                        pipe.send_text("/online\r")
                        time.sleep(0.1)
                        pipe.send_text("1\r")
                        self.assertTrue(ev["online2"].wait(4), "online 2")
                        size_box[0] = Size(rows=30, columns=100)
                        pipe.send_text("/offline\r")
                        self.assertTrue(ev["offline2"].wait(4), "offline 2")
                        pipe.send_text("Turn three\r")
                        self.assertTrue(ev["t3"].wait(4), "turn 3")
                        pipe.send_text("/exit\r")
                    except Exception as exc:
                        errors.append(exc)
                        pipe.send_bytes(b"\x03\x03")

                t = threading.Thread(target=driver, daemon=True)
                t.start()
                with (create_app_session(input=pipe, output=output),
                      patch("prompt_toolkit.application.Application", side_effect=app_factory),
                      patch("raven.peers.console.interactive", return_value=True),
                      patch("raven.setup.peers.transport_available", return_value=True),
                      patch("raven.peers.console.peer_home", return_value=root),
                      patch("raven.peers.console.Network", side_effect=FakeNet),
                      patch("raven.agent.loop.stream_chat", side_effect=fake_stream)):
                    code = tui_app._tui(12345, "local", child, "TestModel", max_tokens=128)
                t.join(3)

            self.assertFalse(errors, f"Mode transition errors: {errors}")
            self.assertEqual(code, 0)
            self.assertEqual(prompts, ["Turn one", "Turn two", "Turn three"])
            self.assertEqual(contexts, [
                [],
                [("Turn one", "Answer 1")],
                [("Turn one", "Answer 1"), ("Turn two", "Answer 2")],
            ])
            emitted = "".join(output.written)
            # First /online re-rendered Turn one in online format
            self.assertIn("You › Turn one", emitted)
            self.assertIn("Raven › Answer 1", emitted)
            self.assertIn("You › Turn two", emitted)
            self.assertIn("Raven › Answer 2", emitted)
            # Final screen frame after the second /offline re-renders Turn one & Turn two cleanly
            # without duplication, and live Turn three renders in offline format without You/Raven labels.
            final_frame = "".join(output.frames[-1])
            restored_part, _, live_part = final_frame.partition("Offline. Peer networking")
            self.assertEqual(restored_part.count("❯ Turn one"), 1)
            self.assertEqual(restored_part.count("❯ Turn two"), 1)
            self.assertEqual(restored_part.count("◆ Answer 1"), 1)
            self.assertEqual(restored_part.count("◆ Answer 2"), 1)
            self.assertEqual(live_part.count("❯ Turn three"), 1)
            self.assertIn("◆ Answer 3", live_part)
            self.assertNotIn("You ›", final_frame)
            self.assertNotIn("Raven ›", final_frame)

    def test_plain_mode_adaptive_offline_and_online_presentation(self):
        from contextlib import redirect_stdout
        import io
        from raven.tui import plain as plain_tui

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = Book(root, "Mira")
            self.addCleanup(book.db.close)

            class FakeNode:
                def __init__(self):
                    self.book = book
                    self.last_sent_rowid = {}
                def talk_directory(self, wait=0.45):
                    return {"requests": [], "legacy_pending": [], "friends": [], "nearby": [],
                            "discovery_active": True, "discovery_error": None}

            node = FakeNode()
            class FakeNet:
                id = "1" * 64
                def __init__(self, *a, **kw):
                    pass
                def call(self, fn, **kw):
                    return fn(node)
                def close(self):
                    pass

            seen_prompts = []
            inputs = iter(["hi offline", "/online", "1", "hi online", "/offline", "hi offline again", "/exit"])
            def fake_input(prompt_str=""):
                seen_prompts.append(prompt_str)
                return next(inputs)

            def fake_stream(port, alias, prompt, *, on_text=None, **kw):
                text = f"echo:{prompt}"
                if on_text:
                    on_text(text)
                return turn.Reply(text, "stop", 8, 3, 30.0)

            child = Mock()
            child.poll.return_value = None
            with (redirect_stdout(io.StringIO()) as out,
                  patch.object(out, "isatty", return_value=True),
                  patch("builtins.input", side_effect=fake_input),
                  patch("raven.peers.console.interactive", return_value=True),
                  patch("raven.setup.peers.transport_available", return_value=True),
                  patch("raven.peers.console.peer_home", return_value=root),
                  patch("raven.peers.console.Network", side_effect=FakeNet),
                  patch("raven.agent.loop.stream_chat", side_effect=fake_stream)):
                code = plain_tui._plain_interactive(12345, "local", child, "TestModel", max_tokens=64)

            self.assertEqual(code, 0)
            # Prompts adapt: offline -> online -> offline
            self.assertFalse(seen_prompts[0].startswith("To Raven"))
            self.assertFalse(seen_prompts[1].startswith("To Raven"))
            self.assertFalse(seen_prompts[2].startswith("To Raven"))  # Network choice while still offline
            self.assertTrue(seen_prompts[3].startswith("To Raven "))
            self.assertTrue(seen_prompts[4].startswith("To Raven "))
            self.assertFalse(seen_prompts[5].startswith("To Raven"))
            text = out.getvalue()
            self.assertIn("echo:hi offline", text)
            self.assertIn("Raven ", text)
            self.assertIn("echo:hi online", text)
            self.assertIn("echo:hi offline again", text)


if __name__ == "__main__":
    unittest.main()
