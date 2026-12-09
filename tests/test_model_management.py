"""Model-management regressions; no GGUF download or GPU required."""
import os
import sys
from contextlib import contextmanager
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

import run
from raven import errors
from raven.engine import stream as engine_stream
from raven.chat import turn
from raven.tui import dependencies
from raven.tui import app as tui_app
from raven import paths
from raven.models import registry, manager as model_manager
from raven.engine import control


def gguf(path):
    path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + bytes(16))


class ModelManagementTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        models = self.root / "models"
        models.mkdir()
        self.qwen = models / registry._PREFERRED_MODEL
        self.other = models / "MiniCPM5-2B-Q4_K_M.gguf"
        gguf(self.qwen)
        gguf(self.other)

    def test_dynamic_discovery_default_and_exact_selection(self):
        self.assertEqual(registry.list_models(), (self.qwen, self.other))
        self.assertEqual(registry.inspect_models(), self.qwen)
        self.assertEqual(registry.inspect_models(model_name=self.other.name), self.other)
        third = self.root / "models" / "Alpha.gguf"
        gguf(third)
        self.assertEqual(registry.list_models(), (self.qwen, third, self.other))
        self.qwen.unlink()
        self.assertEqual(registry.inspect_models(), third)

    def test_reject_path_traversal_and_unknown_selection(self):
        for name in ("../evil.gguf", "/evil.gguf", "foo\\evil.gguf", "no.txt"):
            with self.subTest(name=name), self.assertRaises(errors.RavenError):
                registry.ModelSettings(name)
        with self.assertRaises(errors.RavenError):
            registry.inspect_models(model_name="not-installed.gguf")
        with self.assertRaises(errors.RavenError):
            registry.ModelSettings(self.other.name, "high")

    def test_config_roundtrip_missing_and_corrupt_fallback(self):
        self.assertEqual(registry._load_model_settings(), registry.ModelSettings(self.qwen.name))
        chosen = registry.ModelSettings(self.other.name, "auto")
        registry._save_model_settings(chosen)
        config = self.root / registry._MODEL_CONFIG
        self.assertEqual(json.loads(config.read_text()), {"model": self.other.name, "reasoning": "auto"})
        self.assertEqual(registry._load_model_settings(), chosen)
        self.other.unlink()
        with patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(registry._load_model_settings(), registry.ModelSettings(self.qwen.name))
            config.write_text("{invalid")
            self.assertEqual(registry._load_model_settings(), registry.ModelSettings(self.qwen.name))

    def test_failed_atomic_save_preserves_previous_configuration(self):
        old = registry.ModelSettings(self.qwen.name)
        registry._save_model_settings(old)
        with patch("os.replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                registry._save_model_settings(registry.ModelSettings(self.other.name, "on"))
        self.assertEqual(registry._load_model_settings(), old)
        self.assertEqual(list((self.root / ".raven").glob(".model-config-*")), [])

    def test_capability_metadata_is_explicit_and_missing_is_unknown(self):
        with patch("raven.engine.control._http_get_json", return_value=(200, {"chat_template_caps": {
            "supports_enable_thinking": True, "supports_tool_calls": False}})):
            self.assertEqual(control._runtime_capabilities(1), control.ModelCapabilities(True, False))
        with patch("raven.engine.control._http_get_json", return_value=(200, {"chat_template_caps": {
            "supports_enable_thinking": "yes"}})):
            self.assertEqual(control._runtime_capabilities(1), control.ModelCapabilities())
        with patch("raven.engine.control._http_get_json", side_effect=OSError("unavailable")):
            self.assertEqual(control._runtime_capabilities(1), control.ModelCapabilities())

    def fake_servers(self, *, failing_model=None):
        events = []
        live = []
        child = Mock()
        child.poll.return_value = None

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            self.assertEqual(live, [], "Never load two models simultaneously")
            events.append(("start", settings))
            if settings.model == failing_model:
                raise errors.RavenError("load failed")
            live.append(settings)
            try:
                yield 12345, "alias", child, Path(settings.model).stem
            finally:
                events.append(("stop", settings))
                live.remove(settings)

        return events, live, launch

    def test_switch_stops_old_before_loading_and_saves_after_success(self):
        old = registry.ModelSettings(self.qwen.name)
        new = registry.ModelSettings(self.other.name, "on")
        events, live, launch = self.fake_servers()
        manager = model_manager.ModelManager(Mock())
        with patch("raven.models.manager._managed_server_locked", side_effect=launch), \
                patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities(True, True)):
            manager.start(old)
            try:
                ok, _ = manager.switch(new)
                self.assertTrue(ok)
                self.assertEqual(manager.settings, new)
                self.assertEqual(registry._load_model_settings(), new)
                self.assertEqual(live, [new])
                self.assertEqual(events, [("start", old), ("stop", old), ("start", new)])
                self.assertTrue(manager.switch(new)[0])
                self.assertEqual(len(events), 3)
                # A reasoning-only change is also a server reconfiguration.
                auto = registry.ModelSettings(self.other.name, "auto")
                self.assertTrue(manager.switch(auto)[0])
                self.assertEqual(events[-2:], [("stop", new), ("start", auto)])
            finally:
                manager.close()
        self.assertEqual(live, [])

    def test_failed_switch_rolls_back_without_saving(self):
        old = registry.ModelSettings(self.qwen.name)
        new = registry.ModelSettings(self.other.name, "on")
        registry._save_model_settings(old)
        events, live, launch = self.fake_servers(failing_model=self.other.name)
        manager = model_manager.ModelManager(Mock())
        with patch("raven.models.manager._managed_server_locked", side_effect=launch), \
                patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities(True, True)):
            manager.start(old)
            try:
                ok, message = manager.switch(new)
                self.assertFalse(ok)
                self.assertIn("previous model restored", message)
                self.assertEqual(manager.settings, old)
                self.assertEqual(registry._load_model_settings(), old)
                self.assertEqual(events, [("start", old), ("stop", old), ("start", new), ("start", old)])
                self.assertEqual(live, [old])
            finally:
                manager.close()

    def test_corrupt_candidate_and_cancel_do_not_stop_active_model(self):
        old = registry.ModelSettings(self.qwen.name)
        new = registry.ModelSettings(self.other.name)
        events, live, launch = self.fake_servers()
        manager = model_manager.ModelManager(Mock())
        with patch("raven.models.manager._managed_server_locked", side_effect=launch), \
                patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities()):
            manager.start(old)
            try:
                self.other.write_bytes(b"not a gguf")
                self.assertFalse(manager.switch(new)[0])
                gguf(self.other)
                cancel = Event()
                cancel.set()
                self.assertFalse(manager.switch(new, cancel_event=cancel)[0])
                self.assertEqual(events, [("start", old)])
                self.assertEqual(live, [old])
            finally:
                manager.close()

    def test_known_unsupported_reasoning_rolls_back(self):
        old = registry.ModelSettings(self.qwen.name)
        new = registry.ModelSettings(self.other.name, "on")
        events, live, launch = self.fake_servers()
        manager = model_manager.ModelManager(Mock())
        with patch("raven.models.manager._managed_server_locked", side_effect=launch), \
                patch("raven.models.manager._runtime_capabilities", side_effect=[
                    control.ModelCapabilities(True, True), control.ModelCapabilities(False, False),
                    control.ModelCapabilities(True, True)]):
            manager.start(old)
            try:
                self.assertFalse(manager.switch(new)[0])
                self.assertEqual(manager.settings, old)
                self.assertEqual(live, [old])
                self.assertEqual(events, [("start", old), ("stop", old), ("start", new),
                                          ("stop", new), ("start", old)])
            finally:
                manager.close()

    def test_unsupported_native_tools_not_in_payload(self):
        def fake_stream(port, alias, payload, **kwargs):
            self.assertNotIn("tools", payload)
            self.assertEqual(payload["tool_choice"], "none")
            self.assertNotIn("chat_template_kwargs", payload)
            self.assertFalse(kwargs["allow_tool_calls"])
            return engine_stream._StreamOutcome("Hello", "stop")
        with patch("raven.chat.turn._stream_completion", side_effect=fake_stream) as stream:
            reply = turn.stream_chat(0, "alias", "Hello", tools_enabled=False)
        self.assertEqual(reply.text, "Hello")
        stream.assert_called_once()

    def test_interactive_picker_switches_and_preserves_visible_session(self):
        try:
            # The GGUF fixture overrides _ROOT; load the actual workspace-local UI dependency.
            with patch("raven.paths._ROOT", Path(run.__file__).resolve().parent):
                dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        class Output(DummyOutput):
            def __init__(self):
                self.written = []

            def get_size(self):
                return Size(rows=24, columns=100)

            def write(self, data):
                self.written.append(data)

        output = Output()
        initial, picker, switched, answered = Event(), Event(), Event(), Event()
        categories = Event()
        first_answered = Event()
        loading, allow_switch = Event(), Event()
        cards = []
        errors = []
        old = registry.ModelSettings(self.qwen.name)
        new = registry.ModelSettings(self.other.name, "auto")
        events, live, launch = self.fake_servers()
        manager = model_manager.ModelManager(Mock())
        original_switch = manager.switch

        def delayed_switch(settings, **kwargs):
            if not allow_switch.wait(5):
                raise errors.RavenError("test did not observe loading state")
            return original_switch(settings, **kwargs)

        def factory(*args, **kwargs):
            app = Application(*args, **kwargs)
            original_print = app.print_text

            def record_print(text, *args, **kwargs):
                fragments = "".join(part[1] for part in text)
                if "local intelligence" in fragments:
                    cards.append(fragments)
                return original_print(text, *args, **kwargs)

            app.print_text = record_print
            def observe(app):
                screen = app.renderer.last_rendered_screen
                if screen is None:
                    return
                visible = "\n".join(
                    "".join(screen.data_buffer[y][x].char for x in range(100))
                    for y in range(screen.height))
                if any("Ready" in line and self.qwen.stem in line for line in visible.splitlines()):
                    initial.set()
                if "Select model category" in visible and "Custom" in visible:
                    categories.set()
                if "Select model" in visible and self.other.name in visible:
                    picker.set()
                if any("Loading model..." in line and self.other.stem in line for line in visible.splitlines()):
                    loading.set()
                if any("Ready" in line and self.other.stem in line for line in visible.splitlines()):
                    switched.set()
                emitted = "".join(output.written)
                if "before-switch-answer" in emitted and "Ready" in visible:
                    first_answered.set()
                if "after-switch-answer" in emitted and "Ready" in visible:
                    answered.set()
            app.after_render += observe
            return app

        def fake_stream(port, alias, prompt, *, on_text, context, **kwargs):
            if prompt == "Remember Aldi":
                self.assertEqual(manager.settings, old)
                self.assertEqual(context.turns, ())
                text = "before-switch-answer"
            else:
                self.assertEqual(manager.settings, new)
                self.assertEqual(prompt, "Hello")
                self.assertEqual(len(context.turns), 1)
                self.assertEqual(context.turns[0].user, "Remember Aldi")
                self.assertEqual(context.turns[0].assistant, "before-switch-answer")
                text = "after-switch-answer"
            on_text(text)
            return turn.Reply(text, "stop", 5, 1)

        with patch("raven.models.manager._managed_server_locked", side_effect=launch), \
                patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities(True, True)), \
                create_pipe_input() as pipe:
            manager.start(old)
            def send():
                try:
                    self.assertTrue(initial.wait(3))
                    pipe.send_text("Remember Aldi\r")
                    self.assertTrue(first_answered.wait(3), "first turn committed")
                    pipe.send_text("/model\r")
                    self.assertTrue(categories.wait(3), "category menu")
                    pipe.send_bytes(b"\x1b[A")  # Default wraps to Custom.
                    pipe.send_text("\r")
                    self.assertTrue(picker.wait(3))
                    pipe.send_bytes(b"\x1b[B\x1b[C")
                    pipe.send_text("\r")
                    self.assertTrue(loading.wait(3), "loading should show the candidate")
                    allow_switch.set()
                    self.assertTrue(switched.wait(5))
                    pipe.send_text("Hello\r")
                    self.assertTrue(answered.wait(3))
                    pipe.send_text("/exit\r")
                except Exception as error:
                    errors.append(error)
                    allow_switch.set()
                    pipe.send_bytes(b"\x03")
                    pipe.send_text("/exit\r")
            thread = Thread(target=send, daemon=True)
            thread.start()
            try:
                with create_app_session(input=pipe, output=output), \
                        patch("prompt_toolkit.application.Application", side_effect=factory), \
                        patch("raven.tui.app.stream_chat", side_effect=fake_stream), \
                        patch.object(manager, "switch", side_effect=delayed_switch):
                    self.assertEqual(tui_app._tui(*manager.runtime, max_tokens=20, manager=manager), 0)
            finally:
                manager.close()
            thread.join(2)
        self.assertFalse(errors, errors)
        self.assertEqual(len(cards), 1, "switch must not reprint the welcome banner")
        self.assertNotIn(self.qwen.stem, cards[0])
        self.assertNotIn(self.other.stem, cards[0])
        self.assertEqual(registry._load_model_settings(), new)
        self.assertEqual(live, [])


if __name__ == "__main__":
    unittest.main()
