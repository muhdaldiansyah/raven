"""Exercise Raven's optional M2 path with tiny, synthetic model files."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
import threading
import unittest
from unittest.mock import Mock, patch

from raven import paths
from raven.chat import output_limit
from raven.engine import context, ora, profiles, reasoning, runtime, server, speculative, stream, warmup
from raven.errors import RavenError
from raven.models import registry
from test_runtime_profiles import gguf_with_arch


class OraTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paths, "_ROOT", self.root))
        models = self.root / "models"
        models.mkdir()
        self.settings = registry.ModelSettings(registry.ADVANCED_MODEL)
        first = models / self.settings.model
        second = models / self.settings.model.replace("00001-of", "00002-of")
        gguf_with_arch(first, "qwen4exp")
        gguf_with_arch(second, None)
        self.artifact = registry.find_artifact(first.name)
        shards = tuple((p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (first, second))
        self.enterContext(patch.object(ora, "_SHARDS", shards))
        for d in (paths._LLAMA_DIR, paths._OPTIMIZED_DIR):
            exe = self.root / d / paths._executable_path().name
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"fake")
            exe.chmod(0o755)
        self.executable = str(exe)
        (self.root / ora._FILTER).write_bytes(b"filter")
        self.enterContext(patch.object(ora, "_FILTER_SHA256", hashlib.sha256(b"filter").hexdigest()))
        version = b"raven-ora: startup filter loaded\nversion: 1.2.0-dev (build 13368, commit 7b923e60a)"
        self.probe = self.enterContext(patch.object(ora.subprocess, "check_output", return_value=version))
        self.enterContext(patch.object(ora, "_SERVER", hashlib.sha256(b"fake").hexdigest()))
        self.enterContext(patch.object(ora, "_reference_mac", return_value=True))
        self.enterContext(patch.object(runtime, "optimized", return_value=runtime.optimized("darwin", "arm64")))
        self.enterContext(patch.object(runtime, "optimized_install_problem", return_value=None))
        self.enterContext(patch.object(profiles, "_pressure_level", return_value=1))

    def test_selected_ora_only(self):
        with patch.dict(os.environ, {"DYLD_INSERT_LIBRARIES": "/tmp/other", "GGML_METAL_NO_RESIDENCY": "1"}):
            cmd, env, _, profile = server._server_command(1234, "test", settings=self.settings)
        self.assertIs(profile, profiles.ORA_M2)
        self.assertTrue(profile.needs_normal_pressure)
        self.assertTrue(profile.prompt_reuse)
        self.assertEqual(cmd[cmd.index("--ctx-checkpoints") + 1], "4")
        self.assertEqual(Path(cmd[0]).parent, self.root / paths._OPTIMIZED_DIR)
        for flag, value in (("--ctx-size", "4096"), ("--n-cpu-moe", "20"), ("--n-gpu-layers", "999"),
                            ("--threads", "4"), ("--threads-batch", "4"), ("--lazy-mode", "on"),
                            ("--load-mode", "mmap"), ("--override-tensor", "per_layer_token_embd=CPU"),
                            ("--flash-attn", "on"), ("--fit", "off")):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        self.assertTrue({"--no-warmup", "--no-repack", "--offline", "--no-cache-prompt"} <= set(cmd))
        self.assertNotIn("--cpu-moe", cmd)
        self.assertNotIn("DYLD_INSERT_LIBRARIES", env)
        self.assertNotIn("GGML_METAL_NO_RESIDENCY", env)
        self.assertIn("20 CPU / 20 Metal", server.llama_identity(self.settings, profile).decoding)
        self.assertFalse(speculative.offered(self.settings.model))
        self.assertIsNone(registry.automatic_choice(registry.list_models()))

    def test_ora_reasoning_is_scoped_to_session_and_request(self):
        self.assertEqual(self.settings.reasoning, "on")
        for mode in ("on", "off", "auto"):
            settings = registry.ModelSettings(self.settings.model, mode)
            with self.subTest(mode=mode), patch.object(server, "_start") as start, \
                    server._managed_server_locked(Mock(), settings=settings) as running:
                port, alias, *_ = running.connection
                self.assertNotIn("--reasoning-effort", start.call_args.args[4])
                self.assertEqual(output_limit(port, None), 2048)
                payload = dict(model=alias, messages=[], max_tokens=2048, tool_choice="none")
                for disabled in (False, True):
                    if disabled:
                        payload["chat_template_kwargs"] = {"enable_thinking": False}
                    enabled = mode == "on" and not disabled
                    expected = ({"enable_thinking": True, "reasoning_effort": "low"} if enabled
                                else payload.get("chat_template_kwargs"))
                    with patch.object(context, "_context_post", side_effect=[{"prompt": "p"}, {"tokens": [1]}]) as post:
                        context.template_tokens(port, payload, deadline=1, cancel_event=None)
                    with patch.object(stream, "encode_request", side_effect=RavenError("captured")) as encode:
                        with self.assertRaisesRegex(RavenError, "captured"):
                            stream._stream_completion(port, alias, payload)
                    body = encode.call_args.args[0]
                    self.assertEqual(body.get("reasoning_budget_tokens"), 1664 if enabled else None)
                    for request in (post.call_args_list[0].args[2], body,
                                    json.loads(warmup.Warmup(port, payload, 1)._encode(payload))):
                        self.assertEqual(request.get("chat_template_kwargs"), expected)
                    self.assertFalse(reasoning.ora_fields(port, dict(payload, model="other")))
            self.assertNotIn(port, reasoning.ORA)

    def test_other_host_build_and_model_keep_cpu(self):
        for obj, name, value in ((ora, "_reference_mac", False), (runtime, "optimized", None),
                                 (runtime, "optimized_install_problem", "bad install")):
            with self.subTest(name=name), patch.object(obj, name, return_value=value):
                self.assertIs(profiles.resolve(self.artifact), profiles.QWEN4_SSD)
        with patch.object(ora, "_SERVER", "wrong hash"):
            self.assertIs(profiles.resolve(self.artifact), profiles.QWEN4_SSD)
        self.artifact.files[1].write_bytes(b"other")
        self.assertIs(profiles.resolve(self.artifact), profiles.QWEN4_SSD)

    def test_corrupt_second_shard_and_cancellation(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(KeyboardInterrupt):
            profiles.resolve(self.artifact, cancel_event=event)
        p = self.artifact.files[1]
        p.write_bytes(p.read_bytes()[:-1] + b"X")
        with self.assertRaisesRegex(RavenError, "SHA-256"):
            server._server_command(1234, "test", settings=self.settings)

    def test_filter_absent_invalid_or_not_loaded(self):
        self.probe.return_value = b"build 13368, commit 7b923e60a"
        with self.assertRaisesRegex(RavenError, "not confirmed"):
            ora.launch_environment(self.enterContext(ExitStack()), {}, self.executable)
        path = self.root / ora._FILTER
        path.write_bytes(b"bad")
        with self.assertRaisesRegex(RavenError, "verification"):
            ora.launch_environment(self.enterContext(ExitStack()), {}, self.executable)
        path.unlink()
        self.assertIs(profiles.resolve(self.artifact), profiles.QWEN4_SSD)

    def test_replacing_installed_library_cannot_change_the_probed_copy(self):
        with ExitStack() as stack:
            env = ora.launch_environment(stack, {}, self.executable)
            copied = Path(env["DYLD_INSERT_LIBRARIES"])
            self.assertEqual(self.probe.call_args.kwargs["env"], env)
            (self.root / ora._FILTER).write_bytes(b"replacement")
            self.assertEqual(copied.read_bytes(), b"filter")
        self.assertFalse(copied.exists())

    def install_prefill(self):
        path = self.root / ora._PREFILL
        path.write_bytes(b"prefill")
        self.enterContext(patch.object(ora, "_PREFILL_SHA256", hashlib.sha256(b"prefill").hexdigest()))
        return path

    def test_prefill_is_pinned_private_and_optional(self):
        path = self.install_prefill()
        with ExitStack() as stack:
            with self.assertRaisesRegex(RavenError, "prefill"):
                ora.launch_environment(stack, {}, self.executable)
            self.probe.return_value += b"\nraven-ora: direct prefill loaded\n"
            env = ora.launch_environment(stack, {"DYLD_INSERT_LIBRARIES": "/tmp/other"}, self.executable)
            self.assertEqual(self.probe.call_args.kwargs["env"], env)
            self.assertTrue(ora.direct_prefill(env))
            copies = [Path(p) for p in env["DYLD_INSERT_LIBRARIES"].split(os.pathsep)]
            path.write_bytes(b"wrong")
            self.assertEqual([p.read_bytes() for p in copies], [b"filter", b"prefill"])
            self.probe.reset_mock()
            with self.assertRaisesRegex(RavenError, "verification"):
                ora.launch_environment(stack, {}, self.executable)
            self.probe.assert_not_called()
            rollback = ora.launch_environment(stack, {"RAVEN_ORA_PREFILL": "0"}, self.executable)
            self.assertFalse(ora.direct_prefill(rollback))
            self.assertEqual(Path(rollback["DYLD_INSERT_LIBRARIES"]).read_bytes(), b"filter")
        self.assertFalse(any(p.exists() for p in copies))

    @unittest.skipUnless(hasattr(os, "pread"), "POSIX readiness log")
    def test_prefill_requires_confirmation_in_the_actual_server(self):
        self.install_prefill()
        self.probe.return_value += b"\nraven-ora: direct prefill loaded\n"
        enabled = server.llama_identity(self.settings, profiles.ORA_M2, prefill=True)
        self.assertIn("direct prefill", enabled.decoding)
        self.assertNotIn("direct prefill", server.llama_identity(self.settings, profiles.ORA_M2).decoding)
        for count in range(3):
            def launch(*args, **kwargs):
                log = kwargs["stdout"]
                log.write(b"raven-ora: skipped shard 1 WILLNEED\n" + ora._PREFILL_MARKER * count)
                log.flush()
                return child

            child = Mock()
            with self.subTest(count=count), patch.object(server.subprocess, "Popen", side_effect=launch), \
                    patch.object(server, "_attach_windows_job"), patch.object(server, "_wait_ready"), \
                    patch.object(server, "_runtime_capabilities", return_value=Mock(context=4096)), \
                    patch.object(server, "_stop") as stop, ExitStack() as stack:
                args = stack, Mock(), 1234, "test", [self.executable], {}, "test", profiles.ORA_M2, "llama-server"
                if count == 1:
                    result = server._start(*args, spinner=False, quiet=True, cancel_event=None)
                    self.assertIs(result, child)
                    stop.assert_not_called()
                else:
                    with self.assertRaisesRegex(RavenError, "prefill"):
                        server._start(*args, spinner=False, quiet=True, cancel_event=None)
            stop.assert_called_once_with(child)

    def test_ora_needs_known_normal_pressure(self):
        with patch.object(profiles.sys, "platform", "darwin"):
            for pressure in (None, 2, 4):
                with patch.object(profiles, "_pressure_level", return_value=pressure), self.assertRaises(RavenError):
                    profiles.preflight(profiles.ORA_M2)
            profiles.preflight(profiles.ORA_M2)
            with patch.object(profiles, "_pressure_level", side_effect=[1, 2]), self.assertRaises(RavenError):
                server._server_command(1234, "test", settings=self.settings)

    @unittest.skipUnless(hasattr(os, "pread"), "POSIX readiness log")
    def test_child_filter_scoped_and_failure_reaps_process(self):
        child = Mock()
        with patch.object(server.subprocess, "Popen", return_value=child), \
                patch.object(server, "_attach_windows_job"), patch.object(server, "_wait_ready"), \
                patch.object(server, "_runtime_capabilities", return_value=Mock(context=4096)), \
                patch.object(server, "_stop") as stop, self.assertRaisesRegex(RavenError, "filter"), \
                ExitStack() as stack:
            server._start(stack, Mock(), 1234, "test", [self.executable], {}, "test",
                          profiles.ORA_M2, "llama-server", spinner=False, quiet=True, cancel_event=None)
        stop.assert_called_once_with(child)

    @unittest.skipUnless(hasattr(os, "pread"), "POSIX readiness log")
    def test_exactly_one_marker_and_capacity(self):
        with TemporaryFile() as log:
            for n in range(3):
                log.flush()
                offset = log.tell()
                if n == 1:
                    ora.verify_startup(log, 4096)
                    with self.assertRaisesRegex(RavenError, "4096"):
                        ora.verify_startup(log, 8192)
                else:
                    with self.assertRaisesRegex(RavenError, "filter"):
                        ora.verify_startup(log, 4096)
                self.assertEqual(log.tell(), offset)
                log.write(b"raven-ora: skipped shard 1 WILLNEED\n")
