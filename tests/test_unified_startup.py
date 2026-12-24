"""Ordinary terminal startup, on-demand setup and owner-only decisions."""
from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from raven import paths
from raven.cli import main
from raven.engine import profiles
from raven.engine.control import ModelCapabilities
from raven.engine.server import RunningServer
from raven.errors import RavenError
from raven.models import manager as models
from raven.models.manager import managed_models
from raven.peers.console import Peers
from raven.setup import peers, readiness


class Startup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paths, "_ROOT", self.root))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.enterContext(patch("raven.peers.console.interactive", return_value=True))

    def open(self, *lines, argv=()):
        # Exercise the real CLI and Plain loop, including fallback from a missing TUI.
        with (redirect_stdout(io.StringIO()) as out, patch.object(out, "isatty", return_value=True),
              patch("raven.app._interactive_terminal", return_value=True),
              patch("raven.app._load_tui", side_effect=RavenError("No UI")),
              patch("raven.app.prepare", side_effect=AssertionError("eager setup")),
              patch("platform.machine", side_effect=AssertionError("hardware probe")),
              patch("subprocess.Popen", side_effect=AssertionError("subprocess")),
              patch("socket.socket", side_effect=AssertionError("network")),
              patch("builtins.input", side_effect=[*lines, "/exit"])):
            self.assertEqual(main(list(argv)), 0)
        return out.getvalue()

    def test_offline_no_optional_assets_or_probes(self):
        output = self.open("/status", "/help", "/reset", "/chat", "/friends", "Hello")
        self.assertIn("No local AI model", output)
        self.assertIn("/model", output)
        self.assertIn("Offline. Enter /online", output)
        self.assertNotIn("/compute", output)
        self.assertFalse((self.root / "models").exists())
        self.assertFalse((self.root / "bin").exists())

    def test_model_selected_without_runtime_is_not_ready(self):
        (self.root / "models").mkdir()
        (self.root / "models/Mine.gguf").write_bytes(b"GGUF" + bytes(20))
        output = self.open("Hello")
        self.assertIn("Mine.gguf selected", output)
        self.assertNotIn("ready", output)
        self.assertIn("Use /model", output)

    def installed_model(self):
        weights = self.root / "models/Mine.gguf"
        weights.parent.mkdir()
        weights.write_bytes(b"GGUF\x03" + bytes(19))
        executable = self.root / paths._executable_path()
        executable.parent.mkdir(parents=True)
        executable.touch(mode=0o700)

    def test_messaging_only_skips_startup_with_installed_assets(self):
        self.installed_model()
        output = self.open("/friends", "/status", argv=("--messaging-only",))
        self.assertIn("Mine.gguf selected", output)
        self.assertIn("Offline. Enter /online", output)
        self.assertNotIn("Preparing local AI", output)

    def test_first_input_reuses_background_launch_and_skips_unstarted_prefill(self):
        self.installed_model()
        entered, ready, reaped = threading.Event(), threading.Event(), threading.Event()
        child = Mock()

        @contextmanager
        def server(_lock, **options):
            entered.set()
            try:
                if not ready.wait(2):
                    raise RavenError("Test runtime did not become ready")
                yield RunningServer((1234, "test", child, "Mine"), profiles.GENERIC)
            finally:
                reaped.set()

        with (patch.object(models, "_managed_server_locked", side_effect=server) as launch,
              patch.object(models, "_runtime_capabilities", return_value=ModelCapabilities(context=8192)),
              patch.object(models.ModelManager, "prepare") as prepare,
              managed_models(deferred=True, background=True) as manager):
            self.assertTrue(manager.begin_startup())
            self.assertTrue(entered.wait(2))
            self.assertEqual(manager.startup_phase, "Loading model…")
            self.assertIn("Offline", Peers(manager, self.fail).handle("/friends"))
            waiter = threading.Thread(target=manager.ensure_local)
            waiter.start()
            try:
                self.assertTrue(manager._startup_requested.wait(2))
                self.assertIsNone(manager.run_isolated("isolated", "external"))
            finally:
                ready.set()
                waiter.join(3)
            self.assertFalse(waiter.is_alive())
            self.assertIs(manager.runtime[2], child)
            launch.assert_called_once()
            prepare.assert_not_called()
        self.assertTrue(reaped.is_set())

    def test_exit_cancels_and_reaps_background_loading(self):
        self.installed_model()
        entered, reaped = threading.Event(), threading.Event()

        @contextmanager
        def server(_lock, *, cancel_event, **options):
            try:
                entered.set()
                if cancel_event.wait(2):
                    raise KeyboardInterrupt
                yield self.fail("Loading was not cancelled")
            finally:
                reaped.set()

        with (patch.object(models, "_managed_server_locked", side_effect=server),
              managed_models(deferred=True, background=True) as manager):
            self.assertTrue(manager.begin_startup())
            self.assertTrue(entered.wait(2))
        self.assertTrue(reaped.is_set())
        self.assertIsNone(manager.runtime)
        self.assertFalse(manager.starting)

    def test_decline_model_and_transport_without_side_effects(self):
        with (patch.object(peers, "transport_available", return_value=False),
              patch.object(peers, "install_transport", side_effect=AssertionError),
              patch.object(readiness, "_perform", side_effect=AssertionError),
              managed_models(deferred=True) as manager):
            ui = Peers(manager, self.fail)
            self.assertIn("Iroh", ui.handle("/online"))
            self.assertIn("Offline", ui.handle(""))
            self.assertIn("Qwen3.5-4B", ui.handle("/model"))
            self.assertIn("declined", ui.handle("n"))
            self.assertIsNone(ui.network)
            self.assertIsNone(manager.runtime)
        self.assertFalse((self.root / "models").exists())

    def test_online_continues_after_install(self):
        ui = Peers(None, self.fail)
        with (patch.object(peers, "transport_available", return_value=False),
              patch.object(peers, "install_transport") as install,
              patch("raven.peers.console.peer_home", return_value=self.root),
              patch("raven.peers.console.Network") as network):
            self.assertIn("Install", ui.handle("/online"))
            install.assert_not_called()
            self.assertIn("How should Raven connect", ui.handle("y"))
            install.assert_called_once()
            self.assertIn("display name", ui.handle("2"))
            self.assertIn("Online", ui.handle("Alice"))
            network.assert_called_once()
            self.assertIs(network.call_args.kwargs["internet"], True)
            ui.close()

    def test_cancel_during_transport_install_reaps_staging(self):
        event = threading.Event()
        proc = Mock()
        proc.poll.return_value = None

        def interrupted(timeout):
            event.set()
            raise subprocess.TimeoutExpired("pip", timeout)
        proc.wait.side_effect = interrupted
        with (paths.workspace_lock(), patch("subprocess.Popen") as popen):
            popen.return_value.__enter__.return_value = proc
            with self.assertRaises(KeyboardInterrupt):
                peers.install_transport(event, lambda _: None)
            proc.kill.assert_called_once()
            self.assertIn("--require-hashes", popen.call_args.args[0])
            self.assertFalse(list((self.root / ".raven").glob("iroh-*")))

    def test_failure_releases_model_but_keeps_selection_and_commands(self):
        (self.root / "models").mkdir()
        (self.root / "models/Test.gguf").touch()
        (self.root / ".raven").mkdir()
        config = self.root / ".raven/config.json"
        config.write_text(json.dumps({"model": "Test.gguf", "reasoning": "auto"}))
        with managed_models(deferred=True) as manager:
            self.assertIsNone(manager.runtime)
            with patch.object(manager, "start", side_effect=RavenError("low memory")):
                with self.assertRaisesRegex(RavenError, "low memory"):
                    manager.ensure_local()
            self.assertEqual(manager.settings.reasoning, "auto")
            self.assertIsNone(manager.runtime)
            self.assertIn("Offline", Peers(manager, self.fail).handle("/friends"))

    def test_peer_message_during_tool_approval_never_changes_the_decision(self):
        from raven.tui.app import Terminal
        terminal = Terminal.__new__(Terminal)
        terminal.status = "Awaiting approval [y/n]..."
        terminal.approval = Mock()
        terminal.emit = Mock()
        terminal.notice = Mock()
        terminal.peer_notice("Friend Bob (human) [abcdef123456] > y")
        terminal.approval.set_result.assert_not_called()
        terminal.emit.assert_not_called()
        terminal.notice.assert_called_once()

    def test_full_terminal_shows_a_launch_notice_after_background_loading(self):
        from raven.tui.app import Terminal
        terminal = Terminal.__new__(Terminal)
        terminal.peers = Mock(talking=None)
        terminal.peers.inference_problem.return_value = ""
        terminal.chat = Mock()
        terminal.chat.manager = Mock(starting=False, runtime=(1, "alias", Mock(), "Mine"))
        terminal.chat.manager.take_notice.return_value = "Launch notice."
        terminal.stream, terminal.emit = Mock(), Mock()
        terminal.peer_notice = Mock()
        with patch("raven.tui.app.Foreground", side_effect=RavenError("stop here")):
            terminal.start_turn("Hello", submitted=0.0)
        terminal.peer_notice.assert_called_once_with("Launch notice.")

    def test_slow_processor_probe_is_bounded(self):
        from raven.models import performance
        performance._processor.cache_clear()
        self.addCleanup(performance._processor.cache_clear)
        with (patch("sys.platform", "darwin"), patch("os.uname", create=True),
              patch("subprocess.check_output", side_effect=subprocess.TimeoutExpired("uname", 1)) as probe):
            self.assertEqual(performance._processor()[1], "")
            self.assertEqual(probe.call_args.kwargs["timeout"], 1)
