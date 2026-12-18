"""Kapitsa for the Default model on Apple Silicon; no download, GPU or Kapitsa binary required."""
from contextlib import redirect_stderr
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import threading
import unittest
from unittest.mock import Mock, patch

from raven import errors, paths
from raven.engine import context, control, kapitsa, server, speculative, stream
from raven.models import performance, registry
from raven.setup import assets, readiness

from test_speculative import Workspace


class KapitsaWorkspace(Workspace):
    """The darwin-arm64 workspace plus macOS 15, a stamped Kapitsa stub and a model that matches its pins."""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(kapitsa.platform, "mac_ver", return_value=("15.1", ("", "", ""), "arm64")))
        directory = self.root / assets.KAPITSA_DIR
        directory.mkdir(parents=True)
        self.exe = directory / kapitsa.EXECUTABLE
        self.exe.write_text("#!/bin/sh\n")
        self.exe.chmod(0o755)
        (directory / ".installed.json").write_text(json.dumps(kapitsa.STAMP))
        self.model = self.root / assets.KAPITSA_MODEL_DIR
        self.model.mkdir(parents=True)
        pins = {}
        for name in ("config.json", "model.safetensors"):
            (self.model / name).write_bytes(name.encode())
            pins[name] = (hashlib.sha256(name.encode()).hexdigest(), len(name))
        self.enterContext(patch.dict(assets.KAPITSA_FILES, pins, clear=True))
        self.default = registry.ModelSettings(registry.DEFAULT_MODEL)

    def test_only_the_default_with_every_check_passing_starts_on_kapitsa(self):
        self.assertIsNone(kapitsa.unavailable(self.default))
        self.assertIsNone(kapitsa.unavailable(registry.ModelSettings(registry.DEFAULT_MODEL, "on")))
        for settings in (registry.ModelSettings(self.other.name), self.dflash,
                         registry.ModelSettings(registry.DEFAULT_MODEL, "auto")):
            self.assertIsNotNone(kapitsa.unavailable(settings), settings)
        with patch.object(kapitsa.platform, "mac_ver", return_value=("13.6", ("", "", ""), "arm64")):
            self.assertIn("macOS 14", kapitsa.unavailable(self.default))
        with patch("raven.setup.assets.platform.machine", return_value="x86_64"):
            self.assertIn("Apple Silicon", kapitsa.unavailable(self.default))
        (self.model / "config.json").write_bytes(b"CONFIG.JSON")  # same size, other content
        self.assertIn("SHA-256", kapitsa.unavailable(self.default))
        (self.model / "config.json").write_bytes(b"config.json")
        (self.exe.parent / ".installed.json").unlink()
        self.assertIn("not installed", kapitsa.unavailable(self.default))

    def test_command_is_pinned_loopback_and_isolated_from_the_environment(self):
        with patch.dict("os.environ", {"NI_KFLASH": "0", "KAPITSA_HOME": "/elsewhere"}):
            command, env, label, profile = kapitsa.server_command(18081, "raven-x", settings=self.default)
        self.assertEqual(command[:2], [str(self.exe), "serve"])
        for flag, value in (("--model", str(self.model)), ("--model-id", "raven-x"), ("--host", "127.0.0.1"),
                            ("--port", "18081"), ("--context", "32768"), ("--slots", "1"), ("--disk-cache", "0"),
                            ("--dflash", "none"), ("--spec", "4"), ("--profile", "precise")):
            self.assertEqual(command[command.index(flag) + 1], value)
        self.assertIn("--private", command)
        self.assertEqual(set(env), {"HOME", "PATH", "TMPDIR", "KAPITSA_HOME", "KAPITSA_NO_AUTO_UPDATE",
                                    "KAPITSA_NO_PROMPT"})
        self.assertEqual(env["KAPITSA_HOME"], str(self.root / assets.KAPITSA_STATE))
        self.assertEqual((label, profile), (kapitsa.LABEL, kapitsa.PROFILE))
        self.assertEqual(kapitsa.request_fields(self.default), {"chat_template_kwargs": {"enable_thinking": False}})
        self.assertTrue(performance._identity(self.default)["runtime"].startswith("kapitsa "))

    def install_draft(self):
        draft = self.root / assets.KAPITSA_DRAFT_DIR
        draft.mkdir()
        self.enterContext(patch.dict(assets.KAPITSA_DRAFT_FILES, assets.KAPITSA_FILES, clear=True))
        for name in assets.KAPITSA_DRAFT_FILES:
            (draft / name).write_bytes(name.encode())
        return draft

    def test_auto_and_explicit_kapitsa_can_code_without_a_gguf_draft(self):
        from raven.models.manager import ModelManager
        settings = registry.ModelSettings(registry.DEFAULT_MODEL, speculative="dflash", runtime="kapitsa")
        draft = self.install_draft()
        self.draft.unlink()  # the llama.cpp draft is unrelated
        manager = ModelManager(Mock())
        with patch.object(server, "_start", return_value=Mock()) as start, \
                patch("raven.models.manager._runtime_capabilities",
                      return_value=control.ModelCapabilities(context=32768)):
            try:
                manager.start(settings, warm=False)
                command, env = start.call_args.args[4:6]
                self.assertEqual(command[command.index("--dflash") + 1], str(draft))
                self.assertEqual(command[command.index("--profile") + 1], "precise")
                self.assertEqual(env["NI_NO_MTP"], "1")
                self.assertNotIn("--spec", command)
                self.assertEqual(manager.running_settings, settings)
                self.assertEqual(manager.identity.decoding, "DFlash tree")
                self.assertEqual(performance._identity(settings)["runtime"], kapitsa.DFLASH_PROFILE.name)
                self.assertEqual(speculative.modes(settings.model, "kapitsa"), ("off", "dflash", "on"))
                self.assertIn("dflash", speculative.modes(settings.model))
                self.assertNotIn("dflash", speculative.modes(settings.model, "llama.cpp"))
                manager.close()
                manager.start(self.dflash, warm=False)
                self.assertEqual(manager.running_settings, settings)
                self.assertEqual(manager.settings, self.dflash)
                self.assertEqual(dict(manager.status_lines())["Decoding"], "DFlash tree")
            finally:
                manager.close()
        extra = draft / "extra.safetensors"
        extra.touch()
        self.assertFalse(kapitsa.draft_verified())
        extra.unlink()
        (draft / "config.json").write_bytes(b"CONFIG.JSON")
        self.assertNotIn("dflash", speculative.modes(settings.model))
        with patch.object(server, "_start") as start, self.assertRaisesRegex(errors.RavenError, "SHA-256"):
            manager.start(settings, warm=False)
        start.assert_not_called()
        self.assertIsNone(kapitsa.unavailable(self.default))

    def test_auto_coding_tries_tree_first_and_verifies_the_llama_fallback(self):
        self.install_draft()
        with patch.object(speculative, "unavailable", side_effect=AssertionError("unused GGUF draft")):
            running, starts = self.launch(self.dflash)
            self.assertEqual((running.identity, starts), (server.KAPITSA_DFLASH, ["Kapitsa"]))
        llama = registry.ModelSettings(self.default.model, speculative="dflash", runtime="llama.cpp")
        self.assertEqual(self.launch(llama)[1], ["llama-server"])
        running, starts = self.launch(self.dflash, {"Kapitsa": OSError("failed")})
        self.assertEqual(starts, ["Kapitsa", "llama-server"])
        self.assertIn("DFlash draft", running.identity.decoding)
        self.assertIn("Using llama.cpp", running.notice)
        with self.assertRaises(KeyboardInterrupt):
            self.launch(self.dflash, {"Kapitsa": KeyboardInterrupt()})
        self.assertEqual(control._KAPITSA, {})

    def test_damaged_drafts_change_modes_and_serving_status_but_keep_the_selection(self):
        from raven.models.manager import ModelManager
        draft = self.install_draft()
        (draft / "config.json").write_bytes(b"CONFIG.JSON")
        self.assertIn("dflash", speculative.modes(self.default.model))
        self.assertNotIn("dflash", speculative.modes(self.default.model, "kapitsa"))
        manager = ModelManager(Mock())
        self.addCleanup(manager.close)
        with patch.object(server, "_start", return_value=Mock()) as spawn, \
                patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities(context=32768)):
            manager.start(self.dflash, warm=False)
            self.assertEqual(manager.running_settings.runtime, "llama.cpp")
            self.assertEqual(dict(manager.status_lines())["Mode"], "Coding")
            self.assertIn("SHA-256", manager.speculative_status())
            manager.close()
            self.draft.write_bytes(b"invalid")
            self.assertNotIn("dflash", speculative.modes(self.default.model))
            manager.start(self.dflash, warm=False)
            self.assertEqual(spawn.call_count, 2)
            self.assertEqual(manager.settings, self.dflash)
            self.assertEqual(manager.identity, server.KAPITSA_IDENTITY)
            self.assertEqual(dict(manager.status_lines())["Mode"], "General")
            self.assertIn("Using General", manager.notice)
            manager.close()
            manager.start(registry.ModelSettings(self.default.model, speculative="dflash", runtime="llama.cpp"),
                          warm=False)
            self.assertEqual(manager.running_settings.runtime, "llama.cpp")
            self.assertEqual(manager.identity.decoding, "conventional")

    def test_a_failed_start_falls_back_to_llama_cpp_on_a_new_port(self):
        starts = []

        def start(stack, lock, port, alias, command, env, label, profile, name, **_):
            starts.append((name, port, port in control._KAPITSA))
            if name == "Kapitsa":
                raise errors.RavenError("exited with code 1\nlog tail")
            return Mock()

        with patch.object(server, "_start", side_effect=start):
            with server._managed_server_locked(Mock(), settings=self.default, quiet=True) as running:
                self.assertNotEqual(running.profile, kapitsa.PROFILE)
                self.assertEqual(running.notice, "Kapitsa failed to start (exited with code 1). Using llama.cpp.")
        self.assertEqual([(name, registered) for name, _, registered in starts],
                         [("Kapitsa", True), ("llama-server", False)])
        self.assertNotEqual(starts[0][1], starts[1][1])
        self.assertEqual(control._KAPITSA, {})

        starts.clear()
        with patch.object(server, "_start", return_value=Mock()) as spawn:
            with server._managed_server_locked(Mock(), settings=self.default, quiet=True) as running:
                self.assertIs(running.profile, kapitsa.PROFILE)
                self.assertIsNone(running.notice)
                self.assertIn(running.connection[0], control._KAPITSA)
            self.assertEqual(spawn.call_count, 1)
            with server._managed_server_locked(Mock(), settings=self.dflash, quiet=True) as running:
                self.assertIn("draft-dflash", spawn.call_args.args[4])
        self.assertEqual(control._KAPITSA, {})

    def launch(self, settings, fail=()):
        """Start through the real launcher with _start stubbed; `fail` maps a server name to what it raises."""
        starts = []

        def start(stack, lock, port, alias, command, env, label, profile, name, **_):
            starts.append(name)
            if name in fail:
                raise fail[name]
            return Mock()

        with patch.object(server, "_start", side_effect=start):
            with server._managed_server_locked(Mock(), settings=settings, quiet=True) as running:
                return running, starts

    def test_runtime_choice_is_saved_compatibly_and_an_explicit_choice_never_falls_back(self):
        config = paths.local_path(registry._MODEL_CONFIG)
        registry._save_model_settings(self.default)
        self.assertNotIn("runtime", json.loads(config.read_text()))  # older Raven reads it unchanged
        self.assertEqual(registry._saved_settings().runtime, "auto")
        on_kapitsa = registry.ModelSettings(registry.DEFAULT_MODEL, runtime="kapitsa")
        on_llama = registry.ModelSettings(registry.DEFAULT_MODEL, runtime="llama.cpp")
        registry._save_model_settings(on_llama)
        self.assertEqual(registry._saved_settings(), on_llama)
        with self.assertRaises(errors.RavenError):
            registry.ModelSettings(registry.DEFAULT_MODEL, runtime="mlx")

        running, starts = self.launch(on_llama)
        self.assertEqual((starts, running.notice, running.identity.engine), (["llama-server"], None, "llama.cpp"))
        self.assertEqual(running.identity.checkpoint, f"GGUF {registry.DEFAULT_MODEL}")
        running, starts = self.launch(on_kapitsa)
        self.assertEqual((starts, running.identity), (["Kapitsa"], server.KAPITSA_IDENTITY))
        with self.assertRaisesRegex(errors.RavenError, r"selected but failed to start \(exited with code 1\)"):
            self.launch(on_kapitsa, {"Kapitsa": errors.RavenError("exited with code 1\nlog tail")})
        (self.exe.parent / ".installed.json").unlink()
        with patch.object(server, "_start") as spawn, self.assertRaisesRegex(errors.RavenError, "not installed"):
            self.launch(on_kapitsa)
        spawn.assert_not_called()
        self.assertEqual(control._KAPITSA, {})

    def test_auto_falls_back_once_for_each_startup_failure_and_a_cancel_is_not_one(self):
        for failure in (OSError(13, "Permission denied"), FileNotFoundError(2, "No such file"),
                        errors.RavenError("did not become ready within 120 s"),
                        errors.RavenError("serves another model")):
            with self.subTest(failure=failure):
                running, starts = self.launch(self.default, {"Kapitsa": failure})
                self.assertEqual(starts, ["Kapitsa", "llama-server"])
                self.assertTrue(running.notice.startswith("Kapitsa failed to start ("), running.notice)
                self.assertEqual(running.identity.engine, "llama.cpp")
        with self.assertRaisesRegex(errors.RavenError, "Kapitsa failed to start .* llama.cpp failed too"):
            self.launch(self.default, {"Kapitsa": OSError("spawn failed"), "llama-server": OSError("also")})
        with self.assertRaises(KeyboardInterrupt):
            self.launch(self.default, {"Kapitsa": KeyboardInterrupt()})
        self.assertEqual(control._KAPITSA, {})

    def test_status_and_measurements_name_the_runtime_that_serves_after_a_fallback(self):
        from raven.models.manager import ModelManager
        manager = ModelManager(Mock())
        running, _ = self.launch(self.default, {"Kapitsa": OSError("spawn failed")})
        manager.settings, manager.identity, manager.runtime = self.default, running.identity, (1, "a", Mock(), "m")
        manager.capabilities, manager.profile = control.ModelCapabilities(context=32768), running.profile
        lines = dict(manager.status_lines())
        self.assertTrue(lines["Runtime"].startswith("llama.cpp "), lines)
        self.assertEqual((lines["Mode"], lines["Checkpoint"], lines["Decoding"], lines["Reasoning"], lines["Context"]),
                         ("General", f"GGUF {registry.DEFAULT_MODEL}", "conventional", "Off", "32768"))
        self.assertEqual(manager.running_settings.runtime, "llama.cpp")
        self.assertNotIn("kapitsa", performance._identity(manager.running_settings)["runtime"])
        manager.runtime = manager.identity = None
        self.assertEqual(manager.status_lines(), [])

    def test_the_gguf_is_hashed_only_when_llama_cpp_loads_it(self):
        from raven.models.manager import ModelManager
        llama = registry.ModelSettings(registry.DEFAULT_MODEL, runtime="llama.cpp")
        for settings, hashed in ((self.default, False), (llama, True)):
            manager = ModelManager(Mock(), background=True)
            manager.settings = settings
            with (self.subTest(runtime=settings.runtime), patch.object(manager, "prepare"),
                  patch("raven.models.manager._runtime_capabilities", return_value=control.ModelCapabilities(context=32768)),
                  patch.object(server, "_start", return_value=Mock()) as start,
                  patch.object(server.runtime, "verified_default", return_value=False) as verified):
                try:
                    self.assertTrue(manager.begin_startup())
                    self.assertTrue(manager._startup_done.wait(2))
                    self.assertEqual(verified.called, hashed)
                    self.assertEqual("failed verification" in manager._startup_error, hashed)
                    self.assertEqual(start.called, not hashed)
                finally:
                    manager.stop_startup()
                    manager.close()
        with patch.object(server.runtime, "verified_default", return_value=False), \
                self.assertRaisesRegex(errors.RavenError, r"Kapitsa failed to start \(boom\)\. The Default model failed"):
            self.launch(self.default, {"Kapitsa": OSError("boom")})

    def test_cancel_during_dflash_verification_joins_both_reads_without_fallback(self):
        from raven.models.manager import ModelManager
        draft = self.install_draft()
        manager = ModelManager(Mock(), background=True)
        manager.settings = self.dflash
        reading = threading.Barrier(3, timeout=3)
        workers = []
        digest = server.runtime._sha256_file

        def verify(path, *, cancel_event):
            if path.name == "model.safetensors":
                workers.append(threading.current_thread())
                reading.wait()
                cancel_event.wait(3)
            return digest(path, cancel_event=cancel_event)

        with patch.object(server.runtime, "_sha256_file", verify), patch.object(server, "_start") as start:
            try:
                self.assertTrue(manager.begin_startup())
                reading.wait()
            finally:
                manager.stop_startup()
                manager.close()
            start.assert_not_called()
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertIn("cancelled", manager.startup_status())
        self.assertFalse(any(key[0].endswith("model.safetensors") for key in server.runtime._digests))
        (draft / "model.safetensors").write_bytes(b"MODEL.SAFETENSORS")
        self.assertEqual(kapitsa.unavailable(self.dflash, cancel_event=threading.Event()), kapitsa.DRAFT_UNVERIFIED)


class _FakeKapitsa(BaseHTTPRequestHandler):
    alias = "raven-k"
    posts: list[tuple[str, dict]] = []

    def log_message(self, *_):
        pass

    def _reply(self, doc, content_type="application/json"):
        data = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._reply({"status": "ok"})
        if self.path == "/v1/models":  # the served model and Kapitsa's catalog
            return self._reply({"object": "list", "data": [
                {"id": self.alias, "active": True, "context_length": 32768, "context_fit": 30000},
                {"id": "qwen3.5-4b:4bit", "active": False}]})
        self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.posts.append((self.path, body))
        if self.path == "/v1/messages/count_tokens":
            text = "".join(str(m["content"]) for m in body["messages"])
            return self._reply({"input_tokens": 7 + len(text) + len(body.get("system", ""))})
        if self.path == "/v1/chat/completions" and body.get("stream"):
            chunks = [{"model": self.alias, "choices": [{"index": 0, "delta": {"content": "Hi"}, "finish_reason": None}]},
                      {"model": self.alias, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 5, "completion_tokens": 1}}]
            events = b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"
            return self._reply(events, "text/event-stream")
        if self.path == "/v1/chat/completions":
            return self._reply({"model": self.alias, "choices": [{"index": 0, "finish_reason": "length",
                                                                  "message": {"content": "."}}]})
        self.send_error(404)


class KapitsaProtocolTests(unittest.TestCase):
    """Raven's control calls against a server that answers like Kapitsa 0.2.45."""

    def setUp(self):
        _FakeKapitsa.posts = []
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeKapitsa)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.port = httpd.server_address[1]
        control._KAPITSA[self.port] = (_FakeKapitsa.alias, {"chat_template_kwargs": {"enable_thinking": False}})
        self.addCleanup(control._KAPITSA.pop, self.port, None)
        self.child = Mock(poll=Mock(return_value=None))

    def test_readiness_ignores_the_catalog_and_capacity_is_what_kapitsa_fitted(self):
        control._wait_ready(self.child, self.port, _FakeKapitsa.alias, timeout=5)
        with self.assertRaisesRegex(errors.RavenError, "different server"):
            control._wait_ready(self.child, self.port, "raven-other", timeout=5)
        caps = control._runtime_capabilities(self.port)
        self.assertEqual((caps.context, caps.tools, caps.reasoning, caps.tools_unsupported), (30000, True, True, False))

    def test_counts_use_count_tokens_with_the_same_thinking_switch(self):
        payload = {"model": _FakeKapitsa.alias, "stream": True, "messages": [
            {"role": "system", "content": "sys"}, {"role": "user", "content": "halo"}]}
        self.assertEqual(context._count_context_tokens(self.port, payload, deadline=_later(), cancel_event=None),
                         7 + 4 + 3)
        path, body = _FakeKapitsa.posts[-1]
        self.assertEqual(path, "/v1/messages/count_tokens")
        self.assertEqual(body, {"model": _FakeKapitsa.alias, "system": "sys",
                                "messages": [{"role": "user", "content": "halo"}],
                                "chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual(context._count_text_tokens(self.port, "hello", deadline=_later(), cancel_event=None), 5)

    def test_requests_carry_the_thinking_switch_and_idle_leaves_the_slot_alone(self):
        outcome = stream._stream_completion(self.port, _FakeKapitsa.alias, {"model": _FakeKapitsa.alias,
                                            "stream": True, "messages": [{"role": "user", "content": "Hi"}]})
        self.assertEqual((outcome.text, outcome.finish), ("Hi", "stop"))
        self.assertEqual(_FakeKapitsa.posts[-1][1]["chat_template_kwargs"], {"enable_thinking": False})
        posts = len(_FakeKapitsa.posts)
        control._confirm_idle(self.port, self.child, 5)  # a request would replace the cached conversation
        self.assertEqual(len(_FakeKapitsa.posts), posts)
        self.child.poll.return_value = 1
        with self.assertRaisesRegex(errors.RavenError, "exited"):
            control._confirm_idle(self.port, self.child, 5)


def _later() -> float:
    import time
    return time.monotonic() + 5


class CountRequestTests(unittest.TestCase):
    def test_tool_round_trip_converts_exactly_and_anything_else_is_refused(self):
        tool = {"type": "function", "function": {"name": "read_file", "description": "Read",
                                                 "parameters": {"type": "object"}}}
        payload = {"model": "m", "chat_template_kwargs": {"enable_thinking": False}, "tools": [tool], "messages": [
            {"role": "system", "content": "sys"}, {"role": "user", "content": "read a"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "text"}]}
        self.assertEqual(kapitsa.count_request(payload), {
            "model": "m", "system": "sys", "chat_template_kwargs": {"enable_thinking": False},
            "tools": [{"name": "read_file", "description": "Read", "input_schema": {"type": "object"}}],
            "messages": [{"role": "user", "content": "read a"},
                         {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "read_file",
                                                            "input": {"path": "a"}}]},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1",
                                                       "content": "text"}]}]})
        mixed = dict(payload, messages=[{"role": "assistant", "content": "Let me read it.",
                                         "tool_calls": payload["messages"][2]["tool_calls"]}])
        for bad in ({k: v for k, v in payload.items() if k != "chat_template_kwargs"}, mixed,
                    dict(payload, tools=[{"type": "web_search"}])):
            with self.assertRaisesRegex(errors.RavenError, "exactly"):
                kapitsa.count_request(bad)


class InstallKapitsaTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from raven.setup import provision
        self.provision = provision
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paths, "_ROOT", self.root))
        self.enterContext(patch.object(kapitsa, "supported_host", return_value=True))
        self.exe = self.root / "kapitsa"
        self.enterContext(patch.object(provision, "_install_archive", return_value=self.exe))
        self.enterContext(patch.dict(assets.KAPITSA_FILES, {"config.json": (hashlib.sha256(b"{}").hexdigest(), 2)},
                                     clear=True))
        self.messages = []

    def pull(self, config: str) -> None:  # what `kapitsa pull 4b` leaves in KAPITSA_HOME
        self.exe.write_text("#!/bin/sh\nm=\"$KAPITSA_HOME/models/qwen3.5-4b-4bit\"\n"
                            f"mkdir -p \"$m/dflash2\" && printf '{config}' > \"$m/config.json\"\n")
        self.exe.chmod(0o755)

    def test_pulls_verifies_and_drops_the_unused_drafter(self):
        self.pull("{}")
        self.provision.install_kapitsa(self.root, progress=self.messages.append)
        model = self.root / assets.KAPITSA_MODEL_DIR
        self.assertTrue((model / "config.json").is_file())
        self.assertFalse((model / "dflash2").exists())
        self.assertIn("Installed Kapitsa", self.messages[-1])

    def test_dflash_install_adds_a_missing_draft_and_regular_setup_keeps_it(self):
        self.pull("{}")
        self.provision.install_kapitsa(self.root, progress=self.messages.append)
        with self.exe.open("a") as script:
            script.write('printf "{}" > "$m/dflash2/config.json"\n')
        with patch.dict(assets.KAPITSA_DRAFT_FILES, assets.KAPITSA_FILES, clear=True):
            self.provision.install_kapitsa(self.root, dflash=True, progress=self.messages.append)
            self.assertTrue(kapitsa.draft_verified(self.root))
            self.provision.install_kapitsa(self.root, progress=self.messages.append)
            self.assertTrue(kapitsa.draft_verified(self.root))

    def test_a_mismatch_or_failure_leaves_setup_on_llama_cpp(self):
        self.pull("[]")
        self.provision.install_kapitsa(self.root, progress=self.messages.append)
        self.assertIn("SHA-256 pins", self.messages[-1])
        self.assertIn("runs on llama.cpp", self.messages[-1])
        self.exe.write_text("#!/bin/sh\nexit 3\n")
        self.provision.install_kapitsa(self.root, force=True, progress=self.messages.append)
        self.assertIn("Kapitsa not installed", self.messages[-1])
        before = list(self.messages)
        with patch.object(kapitsa, "supported_host", return_value=False):
            self.provision.install_kapitsa(self.root, progress=self.messages.append)
        self.assertEqual(self.messages, before)  # nothing at all on other hosts

    def test_a_cancel_stops_the_download_and_the_tui_sees_its_progress(self):
        import threading
        import time
        self.exe.write_text("#!/bin/sh\nmkdir -p \"$KAPITSA_HOME/part\" && printf 12345 > \"$KAPITSA_HOME/part/x\"\n"
                            "exec sleep 30\n")
        self.exe.chmod(0o755)
        cancel = threading.Event()

        def progress(message):
            self.messages.append(message)
            if "5 B" in message:
                cancel.set()

        started = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            self.provision.install_kapitsa(self.root, cancel_event=cancel, progress=progress)
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(any("5 B / about" in message for message in self.messages), self.messages)


class KapitsaOfferTests(unittest.TestCase):
    """New installations get Kapitsa with the rest of setup; an existing one is asked once."""

    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paths, "_ROOT", self.root))
        self.enterContext(patch.object(kapitsa, "supported_host", return_value=True))
        self.installed = self.enterContext(patch.object(kapitsa, "installed", return_value=False))
        self.artifacts = self.enterContext(patch.object(readiness, "list_artifacts", return_value=(
            Mock(files=(Path(registry.DEFAULT_MODEL),)),)))
        self.step = readiness.Step("kapitsa", "Kapitsa", "", 1, optional=True)

    def test_asked_once_unless_setup_is_explicit_or_needed_anyway(self):
        self.assertTrue(readiness._offer_kapitsa(False, None))
        with patch("builtins.input", return_value="n"), redirect_stderr(io.StringIO()) as err, \
                patch.object(readiness, "assess", return_value=readiness.Plan((self.step,))):
            readiness.prepare(interactive=True, tui=False)
        self.assertIn("Optional components for this folder", err.getvalue())
        self.assertFalse(readiness._offer_kapitsa(False, None))
        self.assertTrue(readiness._offer_kapitsa(True, None))     # --setup, or other setup is needed
        self.artifacts.return_value = ()
        self.assertTrue(readiness._offer_kapitsa(True, Mock()))   # a new installation: the Default is coming
        self.assertFalse(readiness._offer_kapitsa(True, None))    # no Default model, none coming
        with patch.object(readiness, "assess", return_value=readiness.Plan((self.step,))):
            readiness.prepare(interactive=False, tui=False)       # never blocks a non-interactive start

    def test_model_offers_it_with_the_default_download_only(self):
        self.artifacts.return_value = ()  # a first installation
        exe = self.root / "llama-server"
        exe.write_text("")
        exe.chmod(0o755)
        for need, keys in ((readiness.Step("model", "Qwen3.5-4B", "missing", 3), {"model", "kapitsa"}),
                           (None, set())):  # /model never asks an existing installation
            with patch.object(readiness, "_executable_path", return_value=exe), \
                    patch.object(readiness, "platform_asset", return_value=("", "", 1, "")), \
                    patch.object(readiness, "_model_need", return_value=need):
                self.assertEqual(set(readiness.inference_plan().keys), keys)

    def test_not_offered_when_installed_or_without_the_default_model(self):
        self.installed.return_value = True
        with patch.object(kapitsa, "model_present", return_value=True):
            self.assertFalse(readiness._offer_kapitsa(True, None))
        self.installed.return_value = False
        self.artifacts.return_value = (Mock(files=(self.root / "Other-Q4_K_M.gguf",)),)
        self.assertFalse(readiness._offer_kapitsa(True, None))


if __name__ == "__main__":
    unittest.main()
