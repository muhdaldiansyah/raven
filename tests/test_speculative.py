"""Model-specific runtimes and the optional DFlash speculative profile; no download or GPU required."""
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven import errors, paths
from raven.engine.server import RunningServer
from raven.engine import control, profiles, runtime, server, speculative
from raven.models import manager as model_manager, performance, registry
from raven.setup import assets, provision


def gguf(path: Path, payload: bytes = b"") -> str:
    data = b"GGUF" + (3).to_bytes(4, "little") + bytes(16) + payload
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def install_runtime(directory: Path, stamp: dict, libs: dict[str, str] | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    exe = directory / paths._executable_path().name
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    (directory / ".installed.json").write_text(json.dumps(stamp))
    for name in libs or {}:
        (directory / name).write_bytes(directory.name.encode() + name.encode())
    return exe


class Workspace(unittest.TestCase):
    """Darwin-arm64 workspace: base b13041 in bin/llama, optimized b13368 in bin/llama-b13368, and a
    Default model, b13368 libraries and draft that all verify (pins patched to the fixtures)."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        self.enterContext(patch("raven.setup.assets.platform.system", return_value="Darwin"))
        self.enterContext(patch("raven.setup.assets.platform.machine", return_value="arm64"))
        runtime._digests.clear()
        self.addCleanup(runtime._digests.clear)
        models = self.root / "models"
        self.target = models / registry.DEFAULT_MODEL
        self.other = models / "Other-Q4_K_M.gguf"
        target_sha = gguf(self.target, b"target")
        gguf(self.other)
        self.draft = self.root / assets.DRAFT_PATH
        draft_sha = gguf(self.draft, b"draft")
        self.base_dir = self.root / paths._LLAMA_DIR
        self.opt_dir = self.root / paths._OPTIMIZED_DIR
        install_runtime(self.base_dir, runtime.base().stamp)
        install_runtime(self.opt_dir, runtime.optimized().stamp, runtime.OPTIMIZED_LIBS)
        libs = {n: hashlib.sha256(paths._OPTIMIZED_DIR.name.encode() + n.encode()).hexdigest() for n in runtime.OPTIMIZED_LIBS}
        self.lib = self.opt_dir / next(iter(libs))
        for module, attr, value in ((runtime, "MODEL_SHA256", target_sha),
                                    (runtime, "MODEL_SIZE", self.target.stat().st_size),
                                    (runtime, "OPTIMIZED_LIBS", libs),
                                    (speculative, "DRAFT_SHA256", draft_sha),
                                    (speculative, "DRAFT_SIZE", self.draft.stat().st_size)):
            self.enterContext(patch.object(module, attr, value))
        self.dflash = registry.ModelSettings(registry.DEFAULT_MODEL, "off", "dflash")

    def command_for(self, settings):
        command, *_ = server._server_command(18081, "raven-x", settings=settings)
        return command


class RuntimeSelectionTests(Workspace):
    def test_replacement_during_hash_cannot_authorize_or_cache_the_replacement(self):
        digest = runtime._sha256_file

        def replace_after_read(path, **kwargs):
            result = digest(path, **kwargs)
            replacement = path.with_suffix(".replacement")
            replacement.write_bytes(b"x" * path.stat().st_size)
            replacement.replace(path)
            return result

        with patch.object(runtime, "_sha256_file", replace_after_read):
            self.assertFalse(runtime.verified_default(self.target))
        self.assertFalse(runtime._digests)
        self.assertFalse(runtime.verified_default(self.target))

    def test_digest_cache_rechecks_replacement_with_same_size_and_mtime(self):
        import os
        previous = self.target.stat()
        expected = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.assertTrue(runtime.matches(self.target, expected))
        replacement = self.target.with_suffix(".replacement")
        replacement.write_bytes(b"x" * previous.st_size)
        os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        replacement.replace(self.target)
        self.assertFalse(runtime.matches(self.target, expected))

    def test_pins_base_everywhere_and_optimized_only_on_darwin_arm64(self):
        self.assertEqual(runtime.base().tag, "b13041")
        self.assertEqual(assets.platform_asset("Darwin", "arm64")[1],
                         "83ffec2854024e57601771881029bc06d730ae6f2b3de6b990ada24823472c64")
        self.assertEqual(assets.optimized_asset("Darwin", "arm64"),
                         ("llama-b13368-bin-macos-arm64.tar.gz",
                          "615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c", 17_629_551))
        for system, machine in (("Darwin", "x86_64"), ("Linux", "x86_64"), ("Linux", "aarch64"),
                                ("Windows", "AMD64"), ("Windows", "ARM64")):
            with self.subTest(system=system, machine=machine):
                self.assertIsNone(assets.optimized_asset(system, machine))
                self.assertIn("b13041", assets.platform_asset(system, machine)[0])

    def test_runtime_is_chosen_per_model(self):
        self.assertEqual(self.command_for(registry.ModelSettings(registry.DEFAULT_MODEL))[0],
                         str(self.opt_dir / "llama-server"))
        other = self.command_for(registry.ModelSettings(self.other.name))
        self.assertEqual(other[0], str(self.base_dir / "llama-server"))
        self.assertNotIn("--flash-attn", other)  # custom models keep their previous command
        artifacts = {a.name: a for a in registry.list_artifacts()}
        self.assertIs(profiles.resolve(artifacts[registry.DEFAULT_MODEL]), profiles.DEFAULT_METAL)
        self.assertIs(profiles.resolve(artifacts[self.other.name]), profiles.GENERIC)
        metal = profiles.DEFAULT_METAL
        self.assertEqual(metal.args, (*profiles.GENERIC.args, "--flash-attn", "on"))
        self.assertEqual((metal.prompt_reuse, metal.cancel_seconds),
                         (profiles.GENERIC.prompt_reuse, profiles.GENERIC.cancel_seconds))
        self.assertEqual((metal.context, metal.turn_seconds), (32768, 600))
        self.assertEqual(profiles.DEFAULT_BASE.context, 32768)
        self.assertEqual(profiles.GENERIC.context, 8192)
        self.assertEqual(profiles.QWEN4_SSD.context, 8192)

    def test_advanced_model_stays_on_base_runtime(self):
        shard1 = self.root / "models" / registry.ADVANCED_MODEL
        shard1.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + (1).to_bytes(8, "little") + (1).to_bytes(8, "little")
                           + len(b"general.architecture").to_bytes(8, "little") + b"general.architecture"
                           + (8).to_bytes(4, "little") + (8).to_bytes(8, "little") + b"qwen4exp" + bytes(32))
        gguf(self.root / "models" / registry.ADVANCED_MODEL.replace("00001-of", "00002-of"))
        with patch.object(profiles, "_pressure_level", return_value=1):
            command = self.command_for(registry.ModelSettings(registry.ADVANCED_MODEL))
        self.assertEqual(command[0], str(self.base_dir / "llama-server"))
        self.assertIn("--cpu-moe", command)

    def test_unverified_target_or_missing_optimized_runtime_uses_base_runtime(self):
        cases = (
            ("target", lambda: self.target.write_bytes(self.target.read_bytes() + b"X")),
            ("library", lambda: self.lib.write_bytes(b"b13041 build")),
            ("stamp", lambda: (self.opt_dir / ".installed.json").write_text("{}")),
            ("missing", lambda: __import__("shutil").rmtree(self.opt_dir)),
        )
        for label, damage in cases:
            with self.subTest(label):
                damage()
                runtime._digests.clear()
                command = self.command_for(registry.ModelSettings(registry.DEFAULT_MODEL))
                self.assertEqual(command[0], str(self.base_dir / "llama-server"))
                self.assertNotIn("--flash-attn", command)
                self.assertEqual(command[command.index("--ctx-size") + 1],
                                 "8192" if label == "target" else "32768")
                self.setUp()  # fresh, verified workspace for the next case

    def test_missing_or_non_executable_optimized_executable_uses_base_runtime(self):
        for label, damage in (("not executable", lambda exe: exe.chmod(0o644)), ("missing", Path.unlink)):
            with self.subTest(label):
                damage(self.opt_dir / "llama-server")
                default = registry.ModelSettings(registry.DEFAULT_MODEL)
                self.assertEqual(self.command_for(default)[0], str(self.base_dir / "llama-server"))
                self.assertIsNotNone(speculative.unavailable(self.dflash))
                self.assertTrue(performance._identity(default)["runtime"].startswith("b13041 llama.cpp"))
                self.setUp()

    def test_library_isolation_env(self):
        with patch.dict("os.environ", {"DYLD_LIBRARY_PATH": str(self.base_dir), "DYLD_INSERT_LIBRARIES": "x"}):
            _, env, _, _ = server._server_command(18081, "raven-x",
                                                  settings=registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertFalse(any(k.startswith("DYLD_") for k in env))
        lib_names = set(runtime.OPTIMIZED_LIBS)
        self.assertFalse(lib_names & {p.name for p in self.base_dir.iterdir()})  # never shared directories

    def test_telemetry_names_the_runtime_actually_selected(self):
        default = performance._identity(registry.ModelSettings(registry.DEFAULT_MODEL))
        other = performance._identity(registry.ModelSettings(self.other.name))
        self.assertTrue(default["runtime"].startswith("b13368 llama.cpp metal-fa"), default["runtime"])
        self.assertTrue(other["runtime"].startswith("b13041 llama.cpp"), other["runtime"])
        self.assertTrue(performance._identity(self.dflash)["runtime"].endswith("+dflash"))
        (self.base_dir / ".installed.json").write_text(json.dumps({**runtime.base().stamp, "tag": "b13171"}))
        self.assertTrue(performance._identity(registry.ModelSettings(self.other.name))["runtime"]
                        .startswith("unverified "))


class SettingsTests(unittest.TestCase):
    def test_conventional_is_default_and_dflash_requires_reasoning_off(self):
        self.assertEqual(registry.ModelSettings("a.gguf").speculative, "off")
        self.assertEqual(registry.ModelSettings("a.gguf", "off", "dflash").speculative, "dflash")
        for reasoning in ("auto", "on"):
            with self.subTest(reasoning=reasoning), self.assertRaisesRegex(errors.RavenError, "reasoning off"):
                registry.ModelSettings("a.gguf", reasoning, "dflash")
        with self.assertRaisesRegex(errors.RavenError, "speculative"):
            registry.ModelSettings("a.gguf", "off", "mtp")

    def test_each_mode_is_one_existing_combination_of_settings(self):
        expected = {"General": registry.ModelSettings("a.gguf", "off"),
                    "Coding": registry.ModelSettings("a.gguf", "off", "dflash"),
                    "Reasoning": registry.ModelSettings("a.gguf", "on"),
                    "Automatic": registry.ModelSettings("a.gguf", "auto")}
        self.assertEqual([label for label, _ in speculative.MODES.values()], list(expected))  # menu order
        for choice, (label, _) in speculative.MODES.items():
            with self.subTest(label):
                settings = speculative.settings_for("a.gguf", choice, "kapitsa")
                self.assertEqual(settings, registry.ModelSettings(**{**vars(expected[label]), "runtime": "kapitsa"}))
                self.assertEqual(speculative.choice_of(settings), choice)  # saved settings read back as their mode


class ConfigTests(Workspace):
    def test_roundtrip_and_backward_compatible_config(self):
        config = self.root / registry._MODEL_CONFIG
        registry._save_model_settings(registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertEqual(json.loads(config.read_text()), {"model": registry.DEFAULT_MODEL, "reasoning": "off"})
        registry._save_model_settings(self.dflash)
        self.assertEqual(json.loads(config.read_text())["speculative"], "dflash")
        self.assertEqual(registry._load_model_settings(), self.dflash)
        config.write_text(json.dumps({"model": registry.DEFAULT_MODEL, "reasoning": "on", "speculative": "dflash"}))
        with patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(registry._load_model_settings(), registry.ModelSettings(registry.DEFAULT_MODEL))

    def test_draft_is_never_listed_as_a_model(self):
        names = [p.name for p in registry.list_models()]
        self.assertEqual(names, [registry.DEFAULT_MODEL, self.other.name])
        self.assertNotIn(assets.DRAFT_FILE, names)
        with self.assertRaises(errors.RavenError):
            registry.inspect_models(model_name=assets.DRAFT_FILE)


class EligibilityTests(Workspace):
    def test_verified_qualified_configuration_is_eligible(self):
        self.assertIsNone(speculative.unavailable(self.dflash))
        self.assertTrue(speculative.offered(registry.DEFAULT_MODEL))
        self.assertFalse(speculative.offered(self.other.name))

    def test_modes_offer_only_combinations_the_runtime_can_start(self):
        default, kapitsa_draft = registry.DEFAULT_MODEL, self.root / assets.KAPITSA_DRAFT_DIR / "model.safetensors"
        self.assertEqual(speculative.modes(default), ("off", "dflash", "on", "auto"))
        self.assertEqual(speculative.modes(default, "llama.cpp", reasoning=False), ("off", "dflash", "auto"))
        self.assertEqual(speculative.modes(self.other.name), ("off", "on", "auto"))
        self.assertEqual(speculative.modes(default, "kapitsa"), ("off", "on"))  # no Automatic, no Kapitsa draft yet
        kapitsa_draft.parent.mkdir(parents=True)
        kapitsa_draft.write_bytes(b"draft")
        self.draft.unlink()
        # A lone weights file without a runtime and verified draft package cannot serve Coding.
        self.assertEqual(speculative.modes(default, "kapitsa"), ("off", "on"))
        self.assertEqual(speculative.modes(default), ("off", "on", "auto"))

    def test_picker_drops_a_mode_the_new_runtime_cannot_start(self):
        from raven.tui.selector import ModelPicker
        manager = Mock(settings=registry.ModelSettings(registry.DEFAULT_MODEL, "auto"),
                       capabilities=control.ModelCapabilities(reasoning=True))
        picker = ModelPicker(manager)
        picker.choices = (self.target,)
        picker.move(0)
        self.assertEqual((picker.mode, picker.runtime), ("auto", "auto"))
        with patch("raven.engine.kapitsa.offered", return_value=True):
            picker.change_runtime(1)
        self.assertEqual(picker.settings(), registry.ModelSettings(registry.DEFAULT_MODEL, "off", runtime="kapitsa"))
        picker.change_mode(-1)  # wraps past the end without offering Automatic or Coding on Kapitsa
        self.assertEqual(picker.mode, "on")

    def test_each_unqualified_condition_falls_back(self):
        self.assertIn("not selected", speculative.unavailable(registry.ModelSettings(registry.DEFAULT_MODEL)))
        self.assertIn("Apple Silicon", speculative.unavailable(self.dflash, system="Linux", machine="x86_64"))
        self.assertIn("Apple Silicon", speculative.unavailable(self.dflash, system="Darwin", machine="x86_64"))
        self.assertFalse(speculative.offered(registry.DEFAULT_MODEL, system="Windows", machine="ARM64"))
        other = registry.ModelSettings(self.other.name, "off", "dflash")
        self.assertIn("Default model", speculative.unavailable(other))

    def test_target_runtime_library_and_draft_are_verified_by_hash(self):
        cases = (
            ("target", lambda: self.target.write_bytes(self.target.read_bytes()[:-1] + b"X"), "Default model"),
            ("runtime", lambda: self.lib.write_bytes(b"b13041 build"), "b13368"),
            ("draft-corrupt", lambda: self.draft.write_bytes(self.draft.read_bytes()[:-1] + b"X"), "SHA-256"),
            ("draft-missing", lambda: self.draft.unlink(), "not installed"),
        )
        for label, damage, reason in cases:
            with self.subTest(label):
                saved = {p: p.read_bytes() for p in (self.target, self.lib, self.draft)}
                damage()
                runtime._digests.clear()
                self.assertIn(reason, speculative.unavailable(self.dflash))
                self.assertNotIn("dflash", speculative.modes(registry.DEFAULT_MODEL))
                for p, data in saved.items():
                    p.write_bytes(data)
                runtime._digests.clear()
                self.assertIsNone(speculative.unavailable(self.dflash))
        self.draft.unlink()
        self.assertFalse(speculative.offered(registry.DEFAULT_MODEL))

    def test_server_command_adds_exact_qualified_flags_only_when_eligible(self):
        command, *_ = server._server_command(18081, "raven-x", settings=self.dflash)
        i = command.index("--spec-type")
        self.assertEqual(command[i:], ["--spec-type", "draft-dflash", "-md", str(self.draft),
                                       "--spec-draft-n-max", "7"])
        conventional, *_ = server._server_command(18081, "raven-x",
                                                  settings=registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertNotIn("--spec-type", conventional)
        # One-shot runs decide once, before launch: an ineligible selection never reaches the server.
        registry._save_model_settings(self.dflash)
        self.draft.unlink()
        err = io.StringIO()
        with patch.object(server, "_start", return_value=Mock()) as spawn, patch("sys.stderr", new=err):
            with server.managed_server():
                pass
        spawn.assert_called_once()
        self.assertNotIn("--spec-type", spawn.call_args.args[4])
        self.assertIn("Using General mode", err.getvalue())

    def test_performance_identity_separates_dflash(self):
        conventional = performance._identity(registry.ModelSettings(registry.DEFAULT_MODEL))
        dflash = performance._identity(self.dflash)
        self.assertTrue(dflash["runtime"].endswith("+dflash"))
        self.assertFalse(conventional["runtime"].endswith("+dflash"))
        self.assertTrue(performance._valid_identity(dflash))


class ManagerTests(Workspace):
    def fake_servers(self, *, fail_dflash=False, interrupt_dflash=False):
        events, live = [], []
        child = Mock()
        child.poll.return_value = None

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            self.assertEqual(live, [], "Never load two models simultaneously")
            server._server_command(1, "alias", settings=settings)
            events.append(("start", settings))
            if settings.speculative == "dflash" and interrupt_dflash:
                raise KeyboardInterrupt
            if settings.speculative == "dflash" and fail_dflash:
                raise errors.RavenError("llama-server exited early\nerror: unknown draft arch")
            live.append(settings)
            try:
                yield RunningServer((12345, "alias", child, Path(settings.model).stem), profiles.for_settings(settings))
            finally:
                events.append(("stop", settings))
                live.remove(settings)
        return events, live, launch

    def run_manager(self, launch):
        manager = model_manager.ModelManager(Mock())
        self.enterContext(patch("raven.models.manager._managed_server_locked", side_effect=launch))
        self.enterContext(patch("raven.models.manager._runtime_capabilities",
                                return_value=control.ModelCapabilities(True, True)))
        self.addCleanup(manager.close)
        return manager

    def test_default_start_is_conventional(self):
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        manager.start(registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertFalse(manager.speculative_active)
        self.assertIsNone(manager.notice)
        self.assertEqual(live[0].speculative, "off")

    def test_explicit_selection_switches_once_and_turns_do_not_restart(self):
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        conventional = registry.ModelSettings(registry.DEFAULT_MODEL)
        manager.start(conventional)
        ok, message = manager.switch(self.dflash)
        self.assertTrue(ok)
        self.assertIn("DFlash", message)
        self.assertTrue(manager.speculative_active)
        self.assertEqual(manager.running_settings, self.dflash)
        self.assertEqual(live, [self.dflash])
        self.assertEqual(registry._load_model_settings(), self.dflash)
        self.assertEqual(events, [("start", conventional), ("stop", conventional), ("start", self.dflash)])
        self.assertTrue(manager.switch(self.dflash)[0])  # re-selecting is not a restart
        self.assertEqual(len(events), 3)
        self.assertTrue(manager.switch(conventional)[0])
        self.assertFalse(manager.speculative_active)
        self.assertEqual(live, [conventional])

    def test_failed_speculative_startup_recovers_conventionally_without_replay(self):
        events, live, launch = self.fake_servers(fail_dflash=True)
        manager = self.run_manager(launch)
        manager.start(registry.ModelSettings(registry.DEFAULT_MODEL))
        ok, message = manager.switch(self.dflash)
        self.assertTrue(ok)
        self.assertFalse(manager.speculative_active)
        self.assertIn("DFlash failed to start (llama-server exited early)", message)
        self.assertEqual(manager.settings, self.dflash)  # the explicit selection is kept
        self.assertEqual(manager.running_settings, registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertEqual(live, [registry.ModelSettings(registry.DEFAULT_MODEL)])
        starts = [s for kind, s in events if kind == "start"]
        self.assertEqual([s.speculative for s in starts], ["off", "dflash", "off"])

    def test_unavailable_draft_falls_back_without_attempting_dflash(self):
        self.draft.unlink()
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        manager.start(self.dflash)
        self.assertFalse(manager.speculative_active)
        self.assertIn("not installed", manager.notice)
        self.assertEqual([s.speculative for kind, s in events if kind == "start"], ["off"])

    def test_cancelled_speculative_start_is_not_retried(self):
        events, live, launch = self.fake_servers(interrupt_dflash=True)
        manager = self.run_manager(launch)
        with self.assertRaises(KeyboardInterrupt):
            manager.start(self.dflash)
        self.assertEqual(len(events), 1)
        self.assertEqual(live, [])

    def test_switching_selects_runtime_per_model_with_one_server_and_rollback(self):
        live, executables = [], []

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            self.assertEqual(live, [], "Never run two servers")
            command, *_ = server._server_command(1, "a", settings=settings)
            executables.append(Path(command[0]).parent.name)
            if settings.model == self.other.name and getattr(self, "fail_other", False):
                raise errors.RavenError("load failed")
            live.append(settings)
            try:
                yield RunningServer((1, "a", Mock(poll=Mock(return_value=None)), "label"), profiles.for_settings(settings))
            finally:
                live.remove(settings)

        manager = self.run_manager(launch)
        default, other = registry.ModelSettings(registry.DEFAULT_MODEL), registry.ModelSettings(self.other.name)
        manager.start(default)
        self.assertTrue(manager.switch(other)[0])
        self.assertTrue(manager.switch(self.dflash)[0])
        self.assertTrue(manager.speculative_active)
        self.assertEqual(executables, ["llama-b13368", "llama", "llama-b13368"])
        self.fail_other = True
        ok, message = manager.switch(other)
        self.assertFalse(ok)
        self.assertIn("previous model restored", message)
        self.assertEqual(executables[-2:], ["llama", "llama-b13368"])  # rollback back onto b13368
        self.assertEqual(live, [self.dflash])
        self.assertTrue(manager.speculative_active)

    def test_speculative_profile_keeps_conversation_cache_and_cancel_behavior(self):
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        manager.start(self.dflash)
        self.assertEqual(manager.profile, profiles.for_settings(registry.ModelSettings(registry.DEFAULT_MODEL)))
        self.assertTrue(manager.profile.prompt_reuse)
        self.assertEqual(manager.capabilities.context, 32768)

    def test_phase01_external_session_capacity_follows_switch_and_rollback(self):
        from raven.chat.session import ConversationSession
        events, live, launch = self.fake_servers()
        m = self.run_manager(launch)
        session = ConversationSession(system_instructions="Use brief answers.")
        m._session = session
        default = registry.ModelSettings(registry.DEFAULT_MODEL)
        m.start(default)
        self.assertEqual(session.begin().context_size, 32768)
        session.reset()
        self.assertTrue(m.switch(registry.ModelSettings(self.other.name))[0])
        self.assertEqual(session.begin().context_size, 8192)
        session.reset()
        self.assertTrue(m.switch(default)[0])
        self.assertEqual(session.begin().context_size, 32768)
        self.assertEqual(session.state.system_instructions, "Use brief answers.")


class RemediationTests(Workspace):
    """PR #48 review findings F02-F06."""
    fake_servers = ManagerTests.fake_servers
    run_manager = ManagerTests.run_manager

    def test_f02_performance_identity_uses_installed_runtime(self):
        # An un-upgraded or broken optimized install runs Default on b13041, and telemetry says so.
        (self.opt_dir / ".installed.json").unlink()
        identity = performance._identity(registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertTrue(identity["runtime"].startswith("b13041 llama.cpp"), identity["runtime"])
        (self.base_dir / ".installed.json").unlink()
        self.assertTrue(performance._identity(registry.ModelSettings(registry.DEFAULT_MODEL))["runtime"]
                        .startswith("unverified "))

    def test_f03_reselecting_dflash_after_fallback_retries(self):
        self.draft.rename(self.draft.with_suffix(".hidden"))
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        manager.start(self.dflash)
        self.assertFalse(manager.speculative_active)
        self.draft.with_suffix(".hidden").rename(self.draft)
        ok, message = manager.switch(self.dflash)
        self.assertTrue(ok, message)
        self.assertTrue(manager.speculative_active)
        self.assertEqual(live, [self.dflash])
        restarts = len(events)
        self.assertTrue(manager.switch(self.dflash)[0])  # already active: no restart
        self.assertEqual(len(events), restarts)

    def test_f04_status_line_reports_effective_mode(self):
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        manager.start(registry.ModelSettings(registry.DEFAULT_MODEL))
        self.assertIsNone(manager.speculative_status())
        manager.close()
        manager.start(self.dflash)
        self.assertEqual(manager.speculative_status(), "DFlash active")
        manager.close()
        self.draft.unlink()
        manager.start(self.dflash)
        self.assertIn("not installed", manager.speculative_status())

    def test_f05_draft_path_failure_is_not_fatal(self):
        with patch("raven.setup.provision.local_path", side_effect=errors.RavenError("outside workspace")), \
                patch("sys.stderr", new=io.StringIO()) as err:
            provision._install_draft(self.root, force=False, system="Darwin", machine="arm64")
        self.assertIn("DFlash draft not installed", err.getvalue())

    def test_f06_reported_state_matches_server_arguments(self):
        commands = []

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            command, *_ = server._server_command(1, "a", settings=settings)
            commands.append(command)
            yield RunningServer((1, "a", Mock(), "label"), profiles.for_settings(settings))

        manager = self.run_manager(launch)
        calls = []

        def flaky(settings, **kw):  # eligible at the manager's check, not afterwards
            calls.append(1)
            return None if len(calls) == 1 else "The DFlash draft is not installed."
        with patch.object(speculative, "unavailable", side_effect=flaky), patch("sys.stderr", new=io.StringIO()):
            manager.start(self.dflash)
        self.assertEqual(manager.speculative_active, "--spec-type" in commands[-1])

    def test_f06_failure_after_server_started_closes_it_before_fallback(self):
        events, live, launch = self.fake_servers()
        manager = self.run_manager(launch)
        with patch.object(model_manager.ModelManager, "warm",
                          side_effect=[errors.RavenError("warm-up failed"), None]):
            manager.start(self.dflash)
        self.assertEqual(len(live), 1)
        self.assertFalse(manager.speculative_active)


class OneShotTests(Workspace):
    def test_one_shot_falls_back_once_when_speculative_start_fails(self):
        registry._save_model_settings(self.dflash)
        started = []

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            started.append(settings.speculative)
            if settings.speculative == "dflash":
                raise errors.RavenError("llama-server exited early")
            yield RunningServer((1, "a", Mock(), "label"), profiles.for_settings(settings))

        err = io.StringIO()
        with patch("raven.engine.server._managed_server_locked", side_effect=launch), \
                patch("raven.engine.server.workspace_lock") as lock, patch("sys.stderr", new=err):
            lock.return_value.__enter__.return_value = Mock()
            with server.managed_server() as runtime:
                self.assertEqual(runtime.connection[0], 1)
        self.assertEqual(started, ["dflash", "off"])
        self.assertIn("DFlash failed to start", err.getvalue())


class InstallerTests(Workspace):
    def test_draft_install_is_optional_pinned_and_never_fatal(self):
        with patch("raven.setup.provision._download") as download, patch("sys.stderr", new=io.StringIO()) as err:
            provision._install_draft(self.root, force=False, system="Linux", machine="x86_64")
            download.assert_not_called()
            self.assertIn("only on Apple Silicon", err.getvalue())
        with patch.object(provision, "DRAFT_SHA256", speculative.DRAFT_SHA256), \
                patch.object(provision, "DRAFT_SIZE", speculative.DRAFT_SIZE), \
                patch("raven.setup.provision._download") as download, patch("sys.stderr", new=io.StringIO()):
            provision._install_draft(self.root, force=False, system="Darwin", machine="arm64")
            download.assert_not_called()  # already verified
        self.draft.write_bytes(b"corrupt")
        with patch("raven.setup.provision._download", side_effect=RuntimeError("SHA-256 mismatch")) as download, \
                patch("sys.stderr", new=io.StringIO()) as err:
            provision._install_draft(self.root, force=False, system="Darwin", machine="arm64")
        url = download.call_args.args[0]
        self.assertEqual(url, assets.DRAFT_URL)
        self.assertIn(assets.DRAFT_REVISION, url)
        self.assertEqual(download.call_args.args[2:4], (assets.DRAFT_SHA256, assets.DRAFT_SIZE))
        self.assertFalse(self.draft.exists())  # a corrupt draft is removed, not used
        self.assertIn("conventional inference", err.getvalue())

    def test_optimized_runtime_installs_into_its_own_directory_and_is_optional(self):
        import shutil
        shutil.rmtree(self.opt_dir)
        extracted = []

        def extract(archive, target, exe_name, stamp):
            extracted.append((target, stamp))
            install_runtime(target, stamp)

        with patch("raven.setup.provision._download") as download, \
                patch("raven.setup.provision._extract_llama", side_effect=extract), \
                patch("sys.stderr", new=io.StringIO()):
            provision.install_optimized(self.root, "llama-server", force=False, system="Darwin", machine="arm64")
            self.assertEqual(download.call_args.args[0], assets.release_url("b13368", "llama-b13368-bin-macos-arm64.tar.gz"))
            self.assertEqual(extracted, [(self.opt_dir, runtime.optimized().stamp)])
            provision.install_optimized(self.root, "llama-server", force=False, system="Darwin", machine="arm64")
            self.assertEqual(download.call_count, 1)  # verified stamp: idempotent
            provision.install_optimized(self.root, "llama-server", force=False, system="Linux", machine="x86_64")
            self.assertEqual(download.call_count, 1)  # other platforms: nothing
        shutil.rmtree(self.opt_dir)
        with patch("raven.setup.provision._download", side_effect=RuntimeError("network down")), \
                patch("sys.stderr", new=io.StringIO()) as err:
            provision.install_optimized(self.root, "llama-server", force=False, system="Darwin", machine="arm64")
        self.assertIn("still runs on b13041", err.getvalue())
        self.assertEqual(self.command_for(registry.ModelSettings(registry.DEFAULT_MODEL))[0],
                         str(self.base_dir / "llama-server"))  # conventional inference on b13041 still works

    def test_optimized_archive_cleanup_failure_is_not_fatal(self):
        import shutil
        shutil.rmtree(self.opt_dir)
        for extract in (None, RuntimeError("bad archive")):
            with self.subTest(extract=extract), \
                    patch("raven.setup.provision._download"), \
                    patch("raven.setup.provision._extract_llama", side_effect=extract), \
                    patch("pathlib.Path.unlink", side_effect=PermissionError("cleanup denied")), \
                    patch("sys.stderr", new=io.StringIO()):
                provision.install_optimized(self.root, "llama-server", force=False, system="Darwin", machine="arm64")

    def test_migration_from_single_runtime_layout(self):
        # Earlier revisions of this branch put b13171 in bin/llama: its stamp no longer matches the base pin,
        # so the installer reinstalls b13041 there; Default stays usable on whichever runtime verifies.
        (self.base_dir / ".installed.json").write_text(json.dumps(
            {"tag": "b13171", "asset": "llama-b13171-bin-macos-arm64.tar.gz", "sha256": runtime.optimized().sha256}))
        from raven.setup.archive import _llama_installed
        self.assertFalse(_llama_installed(self.base_dir, "llama-server", runtime.base().stamp))
        self.assertEqual(runtime.tag_of(paths._LLAMA_DIR), "unverified")
        # A pre-integration install (b13041 only, no optimized dir) keeps working unchanged.
        import shutil
        shutil.rmtree(self.opt_dir)
        install_runtime(self.base_dir, runtime.base().stamp)
        self.assertEqual(runtime.tag_of(paths._LLAMA_DIR), "b13041")
        self.assertEqual(self.command_for(registry.ModelSettings(registry.DEFAULT_MODEL))[0],
                         str(self.base_dir / "llama-server"))

    def test_dry_run_lists_draft_only_when_requested(self):
        with patch("sys.stdout", new=io.StringIO()) as out:
            provision.install(self.root, dry_run=True, system="Darwin", machine="arm64")
        self.assertNotIn("DFlash", out.getvalue())
        self.assertIn("/b13368/", out.getvalue())
        with patch("sys.stdout", new=io.StringIO()) as out:
            provision.install(self.root, dry_run=True, system="Darwin", machine="arm64", dflash=True)
        self.assertIn(assets.DRAFT_URL, out.getvalue())


if __name__ == "__main__":
    unittest.main()
