"""Cross-module acquisition journey: real UI/manager/cache/staging, fake network/server."""
from contextlib import contextmanager
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

from raven.chat import turn
from raven.engine import control
from raven.errors import RavenError
from raven.models import acquisition, advisor, advisor_cache, manager, registry
from raven.setup import download
from raven.tui import app as tui_app, dependencies
from test_acquisition import model_bytes
from test_advisor import payload, encode


class Response(io.BytesIO):
    status = 200

    def geturl(self):
        return "https://huggingface.co/verified-file"

    @property
    def headers(self):
        return {"Content-Length": str(len(self.getvalue()))}


class JourneyTests(unittest.TestCase):
    def test_confirm_cancel_download_rollback_and_retry(self):
        dependencies._load_tui()
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", root))
        (root / "models").mkdir()
        raw = model_bytes()
        old_path = root / "models" / registry._PREFERRED_MODEL
        old_path.write_bytes(raw)
        old = registry.ModelSettings(old_path.name)
        registry._save_model_settings(old)
        doc = payload()
        row = doc["models"][0]
        row["file_size_bytes"] = len(raw)
        snap = advisor.normalize(encode(doc), "fast")
        advisor_cache.save(snap, root)
        artifact = acquisition.Artifact(row["artifact_repo_id"], row["artifact_filename"],
                                        "a"*40, hashlib.sha256(raw).hexdigest(), len(raw))
        new = registry.ModelSettings(artifact.local_name)
        attempts, live = [], []
        fail_first = True

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            nonlocal fail_first
            self.assertFalse(live, "Two model servers must never overlap")
            attempts.append(settings)
            if settings == new and fail_first:
                fail_first = False
                raise RavenError("simulated load failure")
            child = Mock()
            child.poll.return_value = None
            live.append(settings)
            try:
                yield 12345, "alias", child, Path(settings.model).stem
            finally:
                live.remove(settings)

        class Output(DummyOutput):
            def get_size(self):
                return Size(rows=36, columns=120)

        ready, category, listing, confirm, rolled_back, switched, answered = (Event() for _ in range(7))
        errors = []
        active = manager.ModelManager(Mock())
        app_holder = []
        rollback_messages = []

        def factory(*args, **kwargs):
            app = Application(*args, **kwargs)
            app_holder.append(app)
            original = app.print_text

            def record(text, *args, **kwargs):
                msg = "".join(part[1] for part in text)
                if "previous model restored" in msg:
                    rollback_messages.append(msg)
                    rolled_back.set()
                if "after acquisition" in msg:
                    answered.set()
                return original(text, *args, **kwargs)

            app.print_text = record

            def observe(app):
                screen = app.renderer.last_rendered_screen
                if screen is None:
                    return
                visible = "\n".join("".join(screen.data_buffer[y][x].char for x in range(120))
                                    for y in range(screen.height))
                if "Ready" in visible and old_path.stem in visible:
                    ready.set()
                if "Select model category" in visible:
                    category.set()
                if "Fast (cached estimates)" in visible:
                    listing.set()
                if "Confirm download and activation" in visible:
                    confirm.set()
                if "Ready" in visible and new.model[:-5] in visible:
                    switched.set()
            app.after_render += observe
            return app

        def fake_stream(port, alias, prompt, *, on_text, **kwargs):
            self.assertEqual(active.settings, new)
            self.assertEqual(prompt, "Hello")
            on_text("after acquisition")
            return turn.Reply("after acquisition", "stop", 5, 64, 25.0)

        # Recommendation browsing is paused in the shipped selector; re-enable it here
        # so the preserved confirm/download/rollback flow stays covered.
        self.enterContext(patch.object(tui_app, "CATEGORIES", ("Default", "Fast", "Best Quality", "Custom")))
        self.enterContext(patch.object(tui_app, "RECOMMENDATIONS", ("Fast", "Best Quality")))
        with patch("raven.models.manager._managed_server_locked", side_effect=launch), patch(
                "raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities()), patch.object(
                acquisition.advisor_provider, "observe_hardware", side_effect=lambda *a: dict(snap["hardware"])), patch.object(
                acquisition, "resolve_artifact", return_value=artifact) as resolve, patch.object(
                download._OPENER, "open", side_effect=lambda *a, **kw: Response(raw)) as network, patch(
                "raven.tui.catalog.sys.platform", "linux"), create_pipe_input() as pipe:
            active.start(old)

            def open_fast():
                category.clear()
                listing.clear()
                confirm.clear()
                pipe.send_text("/model\r")
                self.assertTrue(category.wait(4))
                pipe.send_bytes(b"\x1b[B")
                pipe.send_text("\r")
                self.assertTrue(listing.wait(4))
                pipe.send_text("\r")
                self.assertTrue(confirm.wait(4))

            def send():
                try:
                    self.assertTrue(ready.wait(4))
                    open_fast()
                    self.assertEqual(resolve.call_count, 0)
                    self.assertEqual(network.call_count, 0)
                    # Ctrl+C cancels the confirmation without any network call.
                    ready.clear()
                    pipe.send_bytes(b"\x03")
                    self.assertTrue(ready.wait(4))
                    self.assertEqual(resolve.call_count, 0)
                    open_fast()
                    pipe.send_text("y")
                    self.assertTrue(rolled_back.wait(6))
                    self.assertEqual(active.settings, old)
                    self.assertEqual(registry._load_model_settings(), old)
                    self.assertEqual(network.call_count, 1)
                    open_fast()
                    pipe.send_text("Y")
                    self.assertTrue(switched.wait(6))
                    self.assertEqual(network.call_count, 1, "Verified file reused")
                    self.assertEqual(registry._load_model_settings(), new)
                    pipe.send_text("Hello\r")
                    self.assertTrue(answered.wait(4))
                    pipe.send_text("/exit\r")
                except BaseException as exc:
                    errors.append(exc)
                    if app_holder:
                        running = app_holder[0]
                        if running.loop is not None:
                            running.loop.call_soon_threadsafe(lambda: running.exit(result=1))

            thread = Thread(target=send, daemon=True)
            thread.start()
            try:
                with create_app_session(input=pipe, output=Output()), patch(
                        "prompt_toolkit.application.Application", side_effect=factory), patch(
                        "raven.tui.app.stream_chat", side_effect=fake_stream):
                    result = tui_app._tui(*active.runtime, max_tokens=128, manager=active)
            finally:
                active.close()
            thread.join(2)
        self.assertFalse(errors, errors)
        self.assertEqual(result, 0)
        self.assertEqual(attempts, [old, new, old, new])
        self.assertEqual(len(rollback_messages), 1)
        self.assertFalse(live)
        self.assertEqual((root / "models" / artifact.local_name).read_bytes(), raw)
        self.assertTrue((root / ".raven/performance.json").is_file())
