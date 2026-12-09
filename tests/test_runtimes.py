"""Runtime selection, host detection, Kapitsa adapter and runtime installation (offline)."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

from raven import errors
from raven.chat.turn import _TOOLS, warmup_payload
from raven.engine import host as host_mod, kapitsa, profiles
from raven.engine.control import ModelCapabilities
from raven.engine.llama import LLAMA
from raven.engine.stream import _client_decode_rate
from raven.models import manager as model_manager, registry, runtime_policy as policy
from raven.setup import assets, runtimes as install

APPLE = host_mod.Host("macos", "arm64", True, "Apple M2", 16 * 2**30, (15, 1), "Apple GPU (Metal)")
APPLE_8 = host_mod.Host("macos", "arm64", True, "Apple M1", 8 * 2**30, (15, 1))
APPLE_OLD = host_mod.Host("macos", "arm64", True, "Apple M1", 16 * 2**30, (13, 6))
INTEL = host_mod.Host("macos", "x86_64", False, "Intel Core i7", 16 * 2**30, (14, 0))
LINUX = host_mod.Host("linux", "x86_64", False, "AMD Ryzen", 32 * 2**30)
WINDOWS = host_mod.Host("windows", "x86_64", False, None, 16 * 2**30)


def gguf(path):
    path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + bytes(16))


class Workspace(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        (self.root / "models").mkdir()
        gguf(self.root / "models" / registry.FAST_MODEL)
        install._binary_cache.clear()

    def ready_kapitsa(self):
        self.enterContext(patch.object(install, "kapitsa_need", return_value=install.Need()))
        self.enterContext(patch.object(install, "kapitsa_runtime_installed", return_value=True))
        self.enterContext(patch.object(install, "kapitsa_artifact_verified", return_value=True))


class HostTests(unittest.TestCase):
    def test_arch_normalization_and_summary(self):
        self.assertEqual(host_mod._normalize_arch("AMD64"), "x86_64")
        self.assertEqual(host_mod._normalize_arch("aarch64"), "arm64")
        self.assertEqual(APPLE.summary(), "Apple Silicon · Apple M2 · 16 GB RAM")
        self.assertEqual(LINUX.summary(), "Linux x86_64 · AMD Ryzen · 32 GB RAM")
        self.assertEqual(host_mod.Host("windows", "arm64", False).summary(), "Windows arm64")

    def test_macos_uses_capability_flag_even_under_rosetta(self):
        with patch.object(host_mod, "_sysctl", return_value=["1", str(16 * 2**30), "Apple M2"]), \
                patch("platform.machine", return_value="x86_64"), patch("platform.mac_ver", return_value=("15.1", "", "")):
            found = host_mod._macos()
        self.assertTrue(found.apple_silicon)
        self.assertEqual((found.arch, found.cpu, found.memory_bytes, found.os_version), ("x86_64", "Apple M2", 16 * 2**30, (15, 1)))

    def test_missing_metadata_is_none_not_guessed(self):
        with patch.object(host_mod, "_sysctl", return_value=None), patch("platform.mac_ver", return_value=("", "", "")):
            found = host_mod._macos()
        self.assertFalse(found.apple_silicon)
        self.assertIsNone(found.memory_bytes)
        self.assertIsNone(found.cpu)

    def test_free_disk_uses_nearest_existing_parent(self):
        with TemporaryDirectory() as tmp:
            self.assertGreater(host_mod.free_disk_bytes(Path(tmp) / "a" / "b"), 0)


class PolicyTests(Workspace):
    def rows(self, model=registry.FAST_MODEL, reasoning="off", host=APPLE):
        return {o.runtime.id: o for o in policy.options(model, reasoning, host=host)}

    def test_compatibility_matrix(self):
        for host, support in ((INTEL, "unsupported"), (LINUX, "unsupported"), (WINDOWS, "unsupported"),
                              (APPLE_OLD, "unsupported"), (APPLE_8, "unverified"), (APPLE, "experimental")):
            with self.subTest(host=host.summary()):
                self.assertEqual(self.rows(host=host)["kapitsa"].support, support)
        self.assertEqual(self.rows(host=APPLE)["llama.cpp"].support, "qualified")
        self.assertEqual(self.rows(host=LINUX)["llama.cpp"].support, "unverified")
        self.assertEqual(self.rows(registry.DEFAULT_MODEL)["kapitsa"].support, "unsupported")
        self.assertEqual(self.rows(reasoning="auto")["kapitsa"].support, "unsupported")
        self.assertFalse(self.rows(host=LINUX)["kapitsa"].selectable)

    def test_installation_states(self):
        rows = self.rows()
        self.assertEqual(rows["kapitsa"].state, "Not installed")
        self.assertEqual(rows["kapitsa"].need.artifact_bytes, sum(s for _, s, _ in assets.KAPITSA_MODEL_FILES))
        self.assertEqual(rows["llama.cpp"].state, "Not installed")  # no bin/llama in this workspace
        (self.root / "models" / registry.FAST_MODEL).unlink()
        self.assertEqual(self.rows()["llama.cpp"].need.artifact_bytes, assets.MODEL_SIZE)
        self.assertEqual(self.rows(registry.DEFAULT_MODEL)["llama.cpp"].state, "Model missing")

    def test_unqualified_kapitsa_is_never_default_even_when_installed(self):
        self.ready_kapitsa()
        self.assertTrue(self.rows()["llama.cpp"].recommended)
        self.assertIs(policy.select(registry.FAST_MODEL, "off", host=APPLE)[0], LLAMA)

    def test_qualified_kapitsa_is_default_only_when_installed_and_never_for_qwen4(self):
        self.enterContext(patch.object(policy, "KAPITSA_FAST_QUALIFIED", True))
        self.assertTrue(self.rows()["kapitsa"].recommended)
        self.assertIs(policy.select(registry.FAST_MODEL, "off", host=APPLE)[0], LLAMA)  # no silent download
        self.ready_kapitsa()
        self.assertIs(policy.select(registry.FAST_MODEL, "off", host=APPLE)[0], kapitsa.KAPITSA)
        self.assertIs(policy.select(registry.DEFAULT_MODEL, "off", host=APPLE)[0], LLAMA)
        self.assertIs(policy.select(registry.FAST_MODEL, "off", host=LINUX)[0], LLAMA)
        self.assertIs(policy.select(registry.FAST_MODEL, "auto", host=APPLE)[0], LLAMA)

    def test_explicit_choice_wins_and_unready_choice_is_reported(self):
        self.enterContext(patch.object(policy, "KAPITSA_FAST_QUALIFIED", True))
        runtime, note = policy.select(registry.FAST_MODEL, "off", explicit="kapitsa", host=APPLE)
        self.assertIs(runtime, LLAMA)
        self.assertIn("Kapitsa is not ready", note)
        self.ready_kapitsa()
        self.assertIs(policy.select(registry.FAST_MODEL, "off", explicit="llama.cpp", host=APPLE)[0], LLAMA)
        registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL), runtime="llama.cpp")
        self.assertIs(policy.select(registry.FAST_MODEL, "off", host=APPLE)[0], LLAMA)  # saved choice kept
        runtime, note = policy.select(registry.FAST_MODEL, "off", explicit="kapitsa", host=LINUX)
        self.assertIs(runtime, LLAMA)
        self.assertIn("Apple Silicon", note)
        with self.assertRaises(errors.RavenError):
            policy.select(registry.FAST_MODEL, "off", explicit="vllm", host=APPLE)


class PreferenceTests(Workspace):
    def test_old_configuration_migrates_without_changes(self):
        config = self.root / registry._MODEL_CONFIG
        config.parent.mkdir()
        config.write_text(json.dumps({"model": registry.FAST_MODEL, "reasoning": "on"}))
        self.assertEqual(registry._load_model_settings(), registry.ModelSettings(registry.FAST_MODEL, "on"))
        self.assertEqual(registry._load_runtime_preferences(), {})
        registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL, "off"))
        self.assertEqual(json.loads(config.read_text()), {"model": registry.FAST_MODEL, "reasoning": "off"})

    def test_preferences_per_model_persist_and_invalid_entries_are_ignored(self):
        registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL), runtime="kapitsa")
        registry._save_model_settings(registry.ModelSettings(registry.DEFAULT_MODEL), runtime="llama.cpp")
        registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL, "on"))
        self.assertEqual(registry._load_runtime_preferences(),
                         {registry.FAST_MODEL: "kapitsa", registry.DEFAULT_MODEL: "llama.cpp"})
        config = self.root / registry._MODEL_CONFIG
        doc = json.loads(config.read_text())
        doc["runtimes"].update({"../x.gguf": "kapitsa", "a.gguf": "vllm"})
        config.write_text(json.dumps(doc))
        self.assertEqual(set(registry._load_runtime_preferences()), {registry.FAST_MODEL, registry.DEFAULT_MODEL})
        with self.assertRaises(errors.RavenError):
            registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL), runtime="vllm")

    def test_preferences_are_bounded(self):
        for i in range(40):
            registry._save_model_settings(registry.ModelSettings(f"m{i}.gguf"), runtime="llama.cpp")
        prefs = registry._load_runtime_preferences()
        self.assertEqual(len(prefs), registry._MAX_RUNTIME_PREFERENCES)
        self.assertIn("m39.gguf", prefs)


class CountConversionTests(unittest.TestCase):
    def payload(self, **extra):
        return {"model": "a", "chat_template_kwargs": {"enable_thinking": False}, "messages": [
            {"role": "system", "content": "sys"}, {"role": "user", "content": "q"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "web_search", "arguments": "{\"query\": \"gold\"}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "{\"status\": \"ok\"}"}],
            "tools": [_TOOLS["web_fetch"]], **extra}

    def test_lossless_conversion(self):
        body = kapitsa.to_count_request(self.payload(tool_choice="auto", parallel_tool_calls=False))
        self.assertEqual(body["system"], "sys")
        self.assertEqual(body["messages"][1]["content"][0],
                         {"type": "tool_use", "id": "c1", "name": "web_search", "input": {"query": "gold"}})
        self.assertEqual(body["messages"][2]["content"][0]["type"], "tool_result")
        self.assertEqual(body["tools"][0]["name"], "web_fetch")
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})

    def test_refuses_anything_it_cannot_count_exactly(self):
        for broken in (lambda p: p.pop("chat_template_kwargs"),
                       lambda p: p["messages"].append({"role": "user", "content": [{"type": "image_url"}]}),
                       lambda p: p["messages"].insert(1, {"role": "system", "content": "late system"}),
                       lambda p: p["messages"][2]["tool_calls"][0]["function"].update(arguments="not json")):
            payload = self.payload()
            broken(payload)
            with self.subTest(payload=payload), self.assertRaises(errors.RavenError):
                kapitsa.to_count_request(payload)

    def test_thinking_is_always_explicit(self):
        self.assertEqual(kapitsa.KAPITSA.request_fields("off"), {"chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual(kapitsa.KAPITSA.request_fields("on"), {"chat_template_kwargs": {"enable_thinking": True}})
        self.assertEqual(LLAMA.request_fields("on"), {})
        warm = warmup_payload("a", tools_enabled=True, fields=kapitsa.KAPITSA.request_fields("off"))
        kapitsa.to_count_request(warm)  # the warm-up/idle probe is countable too


class FakeKapitsa(BaseHTTPRequestHandler):
    state: dict = {}

    def log_message(self, *args):
        pass

    def reply(self, code, doc):
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        s = self.state
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self.reply(200, {"data": [{"id": "other:4bit", "active": False},
                                      {"id": s["alias"], "active": True, "display_name": s["display"],
                                       "context_length": 8192, "context_fit": s.get("fit", 8192)}]})
        elif self.path == "/api/version":
            self.reply(200, {"version": s.get("version", assets.KAPITSA_VERSION)})
        else:
            self.reply(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.state.setdefault("posts", []).append((self.path, body))
        if self.path == "/v1/messages/count_tokens":
            self.reply(200, {"input_tokens": 321})
        elif self.path == "/v1/chat/completions":
            time.sleep(self.state.get("busy", 0))
            self.reply(200, {"choices": [{"message": {"content": ""}}]})
        else:
            self.reply(404, {})


class KapitsaAdapterTests(Workspace):
    def setUp(self):
        super().setUp()
        FakeKapitsa.state = {"alias": "raven-a", "display": str(install.kapitsa_model_dir())}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeKapitsa)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.child = Mock()
        self.child.poll.return_value = None

    def test_readiness_verifies_alias_artifact_and_version(self):
        kapitsa.KAPITSA.wait_ready(self.child, self.port, "raven-a", timeout=3)
        FakeKapitsa.state["display"] = "/elsewhere/model"
        with self.assertRaisesRegex(errors.RavenError, "different server"):
            kapitsa.KAPITSA.wait_ready(self.child, self.port, "raven-a", timeout=3)
        FakeKapitsa.state.update(display=str(install.kapitsa_model_dir()), version="0.2.45")
        with self.assertRaisesRegex(errors.RavenError, "pinned version"):
            kapitsa.KAPITSA.wait_ready(self.child, self.port, "raven-a", timeout=3)
        self.child.poll.return_value = 3
        with self.assertRaisesRegex(errors.RavenError, "exited with code 3"):
            kapitsa.KAPITSA.wait_ready(self.child, self.port, "raven-a", timeout=3)

    def test_context_counting_and_idle_probe(self):
        FakeKapitsa.state["fit"] = 6144
        self.assertEqual(kapitsa.KAPITSA.capabilities(self.port), ModelCapabilities(context=6144))
        payload = {"model": "raven-a", "stream": True, "chat_template_kwargs": {"enable_thinking": False},
                   "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]}
        self.assertEqual(kapitsa.KAPITSA.count_tokens(self.port, payload, deadline=time.monotonic() + 5,
                                                      cancel_event=None), 321)
        kapitsa.KAPITSA.confirm_idle(self.port, self.child, 5, payload)
        path, probe = FakeKapitsa.state["posts"][-1]
        self.assertEqual((path, probe["max_tokens"], probe["stream"]), ("/v1/chat/completions", 1, False))
        FakeKapitsa.state["busy"] = 1.0
        with self.assertRaisesRegex(errors.RavenError, "did not release"):
            kapitsa.KAPITSA.confirm_idle(self.port, self.child, 0.3, payload)
        self.assertEqual(kapitsa.KAPITSA.capabilities(1), ModelCapabilities())

    def test_launch_is_clean_private_ram_only_and_refuses_unsupported(self):
        with self.assertRaisesRegex(errors.RavenError, "not installed"):
            kapitsa.KAPITSA.launch(1, "a", registry.ModelSettings(registry.FAST_MODEL))
        self.ready_kapitsa()
        for settings, message in ((registry.ModelSettings(registry.DEFAULT_MODEL), "only Qwen3.5-4B"),
                                  (registry.ModelSettings(registry.FAST_MODEL, "auto"), "not Auto")):
            with self.subTest(settings=settings), self.assertRaisesRegex(errors.RavenError, message):
                kapitsa.KAPITSA.launch(1, "a", settings)
        with patch.dict("os.environ", {"NI_DFLASH": "1", "HF_TOKEN": "secret"}):
            launch = kapitsa.KAPITSA.launch(4321, "raven-a", registry.ModelSettings(registry.FAST_MODEL))
        argv = launch.argv
        for flag, value in (("--private", None), ("--host", "127.0.0.1"), ("--disk-cache", "0"), ("--slots", "1"),
                            ("--model-id", "raven-a"), ("--port", "4321"), ("--context", "8192")):
            self.assertIn(flag, argv)
            if value is not None:
                self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertEqual(launch.env["KAPITSA_NO_AUTO_UPDATE"], "1")
        self.assertNotIn("HF_TOKEN", launch.env)
        self.assertNotIn("NI_DFLASH", launch.env)
        self.assertTrue(launch.profile.prompt_reuse)


class StreamTimingTests(unittest.TestCase):
    def test_client_decode_rate_only_fills_missing_timings(self):
        self.assertEqual(_client_decode_rate((5, 11, None, None), 10.0, 12.0), (5, 11, 5.0, 2000.0))
        self.assertEqual(_client_decode_rate((5, 11, 9.0, 1.0), 10.0, 12.0), (5, 11, 9.0, 1.0))
        self.assertEqual(_client_decode_rate((5, 1, None, None), 10.0, 12.0), (5, 1, None, None))
        self.assertEqual(_client_decode_rate((5, 11, None, None), None, 12.0), (5, 11, None, None))


def _tar(files: dict) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tf.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class InstallTests(Workspace):
    def setUp(self):
        super().setUp()
        self.contents = {"config.json": b"{}", "model.safetensors": b"W" * 64}
        files = tuple((n, len(d), hashlib.sha256(d).hexdigest()) for n, d in self.contents.items())
        self.enterContext(patch.object(assets, "KAPITSA_MODEL_FILES", files))
        self.downloads = []

        def fake_download(url, destination, sha, size, **kwargs):
            self.downloads.append(destination.name)
            if destination.name == getattr(self, "fail_name", None):
                raise KeyboardInterrupt
            data = self.contents.get(destination.name) or self.release
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
            return destination
        self.enterContext(patch.object(install, "_download", side_effect=fake_download))

    def test_artifact_download_verify_stamp_and_reuse(self):
        self.enterContext(patch.object(install, "kapitsa_runtime_installed", return_value=True))
        self.assertEqual(install.kapitsa_need().artifact_bytes, 66)
        install.install_kapitsa()
        self.assertEqual(sorted(self.downloads), ["config.json", "model.safetensors"])
        self.assertTrue(install.kapitsa_artifact_verified())
        self.assertTrue(install.kapitsa_need().ready)
        self.downloads.clear()
        install.install_kapitsa()
        self.assertEqual(self.downloads, [])  # verified files are reused, nothing downloaded
        weights = install.kapitsa_model_dir() / "model.safetensors"
        weights.write_bytes(b"X" * 64)  # same size, different content
        self.assertFalse(install.kapitsa_artifact_verified())
        self.assertTrue(install.kapitsa_need().verify)
        install.install_kapitsa()
        self.assertEqual(self.downloads, ["model.safetensors"])
        self.assertEqual(weights.read_bytes(), b"W" * 64)

    def test_existing_files_are_verified_without_downloading(self):
        self.enterContext(patch.object(install, "kapitsa_runtime_installed", return_value=True))
        directory = install.kapitsa_model_dir()
        directory.mkdir(parents=True)
        for name, data in self.contents.items():
            (directory / name).write_bytes(data)
        (directory / "dflash2").mkdir()  # unrelated existing files are kept
        need = install.kapitsa_need()
        self.assertEqual((need.download_bytes, need.verify), (0, True))
        install.install_kapitsa()
        self.assertEqual(self.downloads, [])
        self.assertTrue((directory / "dflash2").is_dir())

    def test_interruption_and_disk_space_publish_nothing(self):
        self.enterContext(patch.object(install, "kapitsa_runtime_installed", return_value=True))
        self.fail_name = "model.safetensors"
        with self.assertRaises(KeyboardInterrupt):
            install.install_kapitsa()
        self.assertFalse(install.kapitsa_artifact_verified())
        self.assertFalse((install.kapitsa_model_dir() / "model.safetensors").exists())
        del self.fail_name
        with patch.object(install, "free_disk_bytes", return_value=10), \
                self.assertRaisesRegex(errors.RavenError, "Not enough disk space"):
            install.install_kapitsa()

    def test_runtime_release_is_verified_and_previous_installation_kept(self):
        binary = b"\xcf\xfa\xed\xfe fake kapitsa"
        self.release = _tar({"kapitsa-x/kapitsa": binary, "kapitsa-x/LICENSE": b"l"})
        old = install.kapitsa_binary()
        old.parent.mkdir(parents=True)
        old.write_bytes(b"older build")
        with patch.object(assets, "KAPITSA_BINARY_SHA256", hashlib.sha256(binary).hexdigest()), \
                patch.object(assets, "KAPITSA_BINARY_SIZE", len(binary)):
            self.assertFalse(install.kapitsa_runtime_installed())
            install._install_kapitsa_runtime(None, None, None)
            self.assertTrue(install.kapitsa_runtime_installed())
        kept = list((self.root / "bin").glob("kapitsa.previous-*"))
        self.assertEqual(len(kept), 1)
        self.assertEqual((kept[0] / "kapitsa").read_bytes(), b"older build")
        self.assertFalse((self.root / "bin" / assets.KAPITSA_ASSET).exists())

    def test_tampered_release_is_refused(self):
        self.release = _tar({"kapitsa-x/kapitsa": b"tampered"})
        with self.assertRaisesRegex(errors.RavenError, "pinned kapitsa binary"):
            install._install_kapitsa_runtime(None, None, None)
        self.assertFalse(install.kapitsa_binary().exists())


class SwitchTests(Workspace):
    def setUp(self):
        super().setUp()
        self.started = []

        @contextmanager
        def launch(lock, *, settings, runtime=None, **kwargs):
            runtime = runtime or LLAMA
            if runtime.id in getattr(self, "broken", ()):
                raise errors.RavenError(f"{runtime.name} failed to start")
            self.started.append(runtime.id)
            yield 1, "alias", Mock(poll=Mock(return_value=None)), runtime.name
        self.enterContext(patch.object(model_manager, "_managed_server_locked", side_effect=launch))
        self.enterContext(patch("raven.engine.llama._runtime_capabilities", return_value=ModelCapabilities()))
        self.enterContext(patch.object(kapitsa.KapitsaRuntime, "capabilities", return_value=ModelCapabilities(context=8192)))
        self.enterContext(patch.object(model_manager.ModelManager, "warm"))
        self.enterContext(patch.object(host_mod, "detect", return_value=APPLE))
        self.enterContext(patch.object(policy, "detect", return_value=APPLE))
        self.manager = model_manager.ModelManager(Mock())
        self.manager.start(registry.ModelSettings(registry.FAST_MODEL))
        self.config = self.root / registry._MODEL_CONFIG

    def test_switch_runtime_persists_only_after_success(self):
        self.ready_kapitsa()
        ok, message = self.manager.switch(self.manager.settings, runtime="kapitsa")
        self.assertTrue(ok, message)
        self.assertIs(self.manager.adapter, kapitsa.KAPITSA)
        self.assertEqual(self.started, ["llama.cpp", "kapitsa"])
        self.assertEqual(registry._load_runtime_preferences(), {registry.FAST_MODEL: "kapitsa"})
        self.assertEqual(self.manager.request_fields, {"chat_template_kwargs": {"enable_thinking": False}})
        ok, message = self.manager.switch(self.manager.settings, runtime="llama.cpp")
        self.assertTrue(ok)
        self.assertEqual(registry._load_runtime_preferences(), {registry.FAST_MODEL: "llama.cpp"})

    def test_failed_activation_restores_previous_runtime_without_saving(self):
        self.ready_kapitsa()
        self.broken = ("kapitsa",)
        ok, message = self.manager.switch(self.manager.settings, runtime="kapitsa")
        self.assertFalse(ok)
        self.assertIn("previous runtime restored", message)
        self.assertIs(self.manager.adapter, LLAMA)
        self.assertEqual(self.started, ["llama.cpp", "llama.cpp"])
        self.assertFalse(self.config.exists())

    def test_unready_or_incompatible_runtime_never_stops_the_active_one(self):
        ok, message = self.manager.switch(self.manager.settings, runtime="kapitsa")
        self.assertFalse(ok)
        self.assertIn("not ready", message)
        ok, message = self.manager.switch(registry.ModelSettings(registry.FAST_MODEL, "auto"), runtime="kapitsa")
        self.assertFalse(ok)
        self.assertEqual(self.started, ["llama.cpp"])

    def test_activate_installs_then_switches_and_cancel_keeps_runtime(self):
        calls = []
        with patch.object(install, "install_kapitsa", side_effect=KeyboardInterrupt):
            ok, message = self.manager.activate_runtime("kapitsa", cancel_event=Event())
        self.assertFalse(ok)
        self.assertIn("cancelled", message)
        self.assertEqual(self.started, ["llama.cpp"])

        def installed(**kwargs):
            calls.append(kwargs)
            self.ready_kapitsa()
        with patch.object(install, "install_kapitsa", side_effect=installed):
            ok, message = self.manager.activate_runtime("kapitsa", progress=lambda m: None)
        self.assertTrue(ok, message)
        self.assertEqual(len(calls), 1)
        self.assertIs(self.manager.adapter, kapitsa.KAPITSA)
        ok, message = self.manager.activate_runtime("kapitsa")
        self.assertIn("already active", message)

    def test_kapitsa_start_failure_falls_back_to_llama_with_reason(self):
        self.manager.close()
        self.ready_kapitsa()
        registry._save_model_settings(registry.ModelSettings(registry.FAST_MODEL), runtime="kapitsa")
        self.broken = ("kapitsa",)
        model_manager._start_selected(self.manager, registry.ModelSettings(registry.FAST_MODEL), spinner=False)
        self.assertIs(self.manager.adapter, LLAMA)
        self.assertIn("Kapitsa could not start", self.manager.notice)
        self.assertEqual(registry._load_runtime_preferences(), {registry.FAST_MODEL: "kapitsa"})  # unchanged

    def test_qwen4_keeps_its_qualified_llama_profile(self):
        self.assertEqual(profiles._BY_ARCHITECTURE, {"qwen4exp": profiles.QWEN4_SSD})
        self.assertIn("--cpu-moe", profiles.QWEN4_SSD.args)
        self.ready_kapitsa()
        with patch.object(policy, "KAPITSA_FAST_QUALIFIED", True):
            self.assertIs(policy.select(registry.DEFAULT_MODEL, "off", host=APPLE)[0], LLAMA)


if __name__ == "__main__":
    unittest.main()
