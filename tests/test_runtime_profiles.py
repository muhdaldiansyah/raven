"""Logical split models, deterministic runtime profiles and active context size."""
from contextlib import contextmanager
import io
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven import errors, paths
from raven.chat import session as cv
from raven.chat import turn
from raven.chat.context_projection import InputOverflow
from raven.engine.server import RunningServer
from raven.engine import control, profiles, server
from raven.models import manager as model_manager, registry
from raven.models.gguf import architecture, MAX_ARRAY, MAX_KEYS, MAX_METADATA


def gguf_with_arch(path: Path, arch: str | None) -> None:
    def text(value: str) -> bytes:
        raw = value.encode()
        return struct.pack("<Q", len(raw)) + raw
    keys = b""
    count = 0
    if arch is not None:
        keys += text("general.architecture") + struct.pack("<I", 8) + text(arch)
        count += 1
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 1, count) + keys + bytes(32))


SHARD1 = "Big-00001-of-00002.gguf"
SHARD2 = "Big-00002-of-00002.gguf"


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.models = self.root / "models"
        self.models.mkdir()

    def test_split_set_is_one_model_and_secondary_shard_is_never_selectable(self):
        gguf_with_arch(self.models / SHARD2, None)
        self.assertEqual(registry.list_models(self.root), ())
        with self.assertRaisesRegex(errors.RavenError, "incomplete: 1 of 2"):
            registry.find_artifact(SHARD1, self.root)
        with self.assertRaisesRegex(errors.RavenError, "secondary shard"):
            registry.find_artifact(SHARD2, self.root)
        gguf_with_arch(self.models / SHARD1, "qwen4exp")
        (artifact,) = registry.list_artifacts(self.root)
        self.assertTrue(artifact.complete)
        self.assertEqual([p.name for p in artifact.files], [SHARD1, SHARD2])
        self.assertEqual([p.name for p in registry.list_models(self.root)], [SHARD1])
        with self.assertRaisesRegex(errors.RavenError, "secondary shard"):
            registry.inspect_models(self.root, model_name=SHARD2)

    def test_default_is_chosen_without_saved_selection_even_with_advanced_installed(self):
        gguf_with_arch(self.models / "Alpha.gguf", "llama")
        self.assertEqual(registry.inspect_models(self.root).name, "Alpha.gguf")
        gguf_with_arch(self.models / registry.DEFAULT_MODEL, "qwen35")
        self.assertEqual(registry.inspect_models(self.root).name, registry.DEFAULT_MODEL)
        gguf_with_arch(self.models / registry.ADVANCED_MODEL, "qwen4exp")
        gguf_with_arch(self.models / registry.ADVANCED_MODEL.replace("00001-of", "00002-of"), None)
        self.assertEqual(registry.inspect_models(self.root).name, registry.DEFAULT_MODEL)
        self.assertEqual(registry._load_model_settings(self.root), registry.ModelSettings(registry.DEFAULT_MODEL))

    def test_bounded_architecture_lookup(self):
        def string(data):
            return struct.pack("<Q", len(data)) + data

        def entry(key, kind, value):
            return string(key) + struct.pack("<I", kind) + value

        def header(count):
            return b"GGUF" + struct.pack("<IQQ", 3, 1, count)

        target = self.models / "metadata.gguf"
        # Profile lookup must work on split and experimental local models.
        for arch in (b"qwen35", b"qwen4exp"):
            fields = [entry(b"split.count", 4, struct.pack("<I", 2)),
                      entry(arch + b".context_length", 4, struct.pack("<I", 4096)),
                      entry(b"name", 8, string(b"local")),
                      entry(b"ids", 9, struct.pack("<IQII", 4, 2, 1, 2)),
                      entry(b"tokens", 9, struct.pack("<IQ", 8, 1) + string(b"x")),
                      entry(b"general.architecture", 8, string(arch))]
            target.write_bytes(header(len(fields)) + b"".join(fields))
            self.assertEqual(architecture(target), arch.decode())

        valid = fields[-1]
        for data in (b"not GGUF", (header(1) + valid)[:30], header(MAX_KEYS + 1) + valid,
                     header(1) + entry(b"general.architecture", 8, string(b"\xff")),
                     header(1) + entry(b"general.architecture", 8, string(b"x" * 4097)),
                     header(2) + entry(b"bad", 8, struct.pack("<Q", MAX_METADATA + 1)) + valid,
                     header(2) + entry(b"bad", 9, struct.pack("<IQ", 4, MAX_ARRAY + 1)) + valid,
                     header(2) + entry(b"bad", 9, struct.pack("<IQ", 9, 0)) + valid,
                     header(2) + entry(b"bad", 999, b"") + valid):
            target.write_bytes(data)
            with self.subTest(data=data[:50]):
                self.assertIsNone(architecture(target))

    def test_validate_artifact_checks_every_shard(self):
        gguf_with_arch(self.models / SHARD1, "qwen4exp")
        (self.models / SHARD2).write_bytes(b"NOT_GGUF")
        (artifact,) = registry.list_artifacts(self.root)
        with self.assertRaisesRegex(errors.RavenError, "Invalid or corrupted GGUF"):
            registry.validate_artifact(artifact)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        self.models = self.root / "models"
        self.models.mkdir()
        exe = self.root / paths._executable_path()
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)

    def test_resolution_is_by_gguf_architecture(self):
        gguf_with_arch(self.models / SHARD1, "qwen4exp")
        gguf_with_arch(self.models / SHARD2, None)
        gguf_with_arch(self.models / "small.gguf", "qwen35")
        gguf_with_arch(self.models / "bare.gguf", None)
        self.assertEqual(architecture(self.models / SHARD1), "qwen4exp")
        self.assertIsNone(architecture(self.models / "bare.gguf"))
        artifacts = {a.name: a for a in registry.list_artifacts(self.root)}
        self.assertIs(profiles.resolve(artifacts[SHARD1]), profiles.QWEN4_SSD)
        self.assertIs(profiles.resolve(artifacts["small.gguf"]), profiles.GENERIC)
        self.assertIs(profiles.resolve(artifacts["bare.gguf"]), profiles.GENERIC)

    def test_server_command_applies_profile_args_context_env_and_label(self):
        gguf_with_arch(self.models / SHARD1, "qwen4exp")
        gguf_with_arch(self.models / SHARD2, None)
        with patch.dict(os.environ, {"GGML_OP_OFFLOAD_MIN_BATCH": "1", "GGML_X": "y", "LLAMA_ARG_N_GPU_LAYERS": "99"}), \
                patch.object(profiles, "_pressure_level", return_value=1):
            command, env, label, profile = server._server_command(
                18081, "raven-x", settings=registry.ModelSettings(SHARD1))
        self.assertIs(profile, profiles.QWEN4_SSD)
        self.assertEqual(label, "Big")
        self.assertEqual(Path(command[command.index("-m") + 1]).name, SHARD1)
        self.assertEqual(command[command.index("--ctx-size") + 1], str(profile.context))
        self.assertEqual(command[command.index("--n-gpu-layers") + 1], "0")
        for flag in ("--cpu-moe", "--no-repack", "--no-cache-prompt", "--jinja"):
            self.assertIn(flag, command)
        self.assertEqual(env["GGML_OP_OFFLOAD_MIN_BATCH"], "256")
        self.assertNotIn("GGML_X", env)
        self.assertFalse(any(k.startswith("LLAMA_") for k in env))

    def test_generic_profile_keeps_previous_command(self):
        gguf_with_arch(self.models / "small.gguf", "qwen35")
        command, env, label, profile = server._server_command(18081, "raven-x",
                                                              settings=registry.ModelSettings("small.gguf"))
        self.assertIs(profile, profiles.GENERIC)
        self.assertEqual(command[command.index("--ctx-size") + 1], str(cv.CONTEXT_SIZE))
        self.assertNotIn("--cpu-moe", command)
        self.assertEqual(label, "small")

    def test_turn_bound_follows_the_selected_model(self):
        gguf_with_arch(self.models / SHARD1, "qwen4exp")
        gguf_with_arch(self.models / SHARD2, None)
        gguf_with_arch(self.models / "small.gguf", "qwen35")
        self.assertEqual(profiles.for_settings(registry.ModelSettings(SHARD1)).turn_seconds, 600)
        self.assertEqual(profiles.for_settings(registry.ModelSettings("small.gguf")).turn_seconds,
                         profiles.GENERIC.turn_seconds)
        self.assertIs(profiles.for_settings(registry.ModelSettings("missing.gguf")), profiles.GENERIC)
        self.assertIs(profiles.for_settings(registry.ModelSettings(SHARD2)), profiles.GENERIC)

    def test_preflight_refuses_streaming_profile_under_pressure(self):
        with patch.object(profiles.sys, "platform", "darwin"), \
                patch.object(profiles, "_pressure_level", return_value=2):
            with self.assertRaisesRegex(errors.RavenError, "memory pressure"):
                profiles.preflight(profiles.QWEN4_SSD)
            profiles.preflight(profiles.GENERIC)
        with patch.object(profiles.sys, "platform", "darwin"), \
                patch.object(profiles, "_pressure_level", return_value=1):
            profiles.preflight(profiles.QWEN4_SSD)


class ContextSizeTests(unittest.TestCase):
    def test_props_context_is_reported(self):
        doc = {"default_generation_settings": {"n_ctx": 4096},
               "chat_template_caps": {"supports_tool_calls": True}}
        with patch.object(control, "_http_get_json", return_value=(200, doc)):
            caps = control._runtime_capabilities(1)
        self.assertEqual((caps.context, caps.tools), (4096, True))
        with patch.object(control, "_http_get_json", return_value=(200, {"default_generation_settings": {"n_ctx": "x"}})):
            self.assertIsNone(control._runtime_capabilities(1).context)

    def test_fit_context_and_status_use_active_context(self):
        s = cv.ConversationSession()
        s.context_size = 2048
        context = s.begin()
        self.assertEqual(context.context_size, 2048)
        with patch.object(turn, "_count_context_tokens", return_value=1700) as count, \
                patch.object(turn, "_stream_completion", return_value=Mock(text="ok", finish="stop")) as send:
            reply = turn.stream_chat(1, "a", "hi", max_tokens=64, context=context)
            self.assertEqual(reply.context_usage, (1700, 0, 0))
            self.assertTrue(s.commit(context, "hi", "ok", finish="stop", usage=reply.context_usage,
                                     output_reservation=reply.output_reservation))
            self.assertIn("1700/2048", s.status())
            count.return_value = 1800
            with self.assertRaises(InputOverflow):
                turn.stream_chat(1, "a", "hi", max_tokens=64, context=s.begin())
            send.assert_called_once()

    def test_output_budget_is_clamped_to_half_the_window(self):
        seen = {}

        def fake_stream(port, alias, payload, **kwargs):
            seen["max_tokens"] = payload["max_tokens"]
            return Mock(finish="stop", text="ok", tool_calls=(), input_tokens=1, output_tokens=1,
                        decode_tps=None, predicted_ms=None)
        s = cv.ConversationSession()
        s.context_size = 2048
        with patch.object(turn, "_stream_completion", side_effect=fake_stream), \
                patch.object(turn, "_count_context_tokens", return_value=10):
            turn.stream_chat(1, "a", "hi", max_tokens=4096, context=s.begin())
        self.assertEqual(seen["max_tokens"], 1024)

    def test_prompt_reuse_is_opt_in_per_request(self):
        sent = []

        def fake_stream(port, alias, payload, **kwargs):
            sent.append(payload["cache_prompt"])
            return Mock(finish="stop", text="ok", tool_calls=(), input_tokens=1, output_tokens=1,
                        decode_tps=None, predicted_ms=None)
        with patch.object(turn, "_stream_completion", side_effect=fake_stream):
            turn.stream_chat(1, "a", "hi")
            turn.stream_chat(1, "a", "hi", cache_prompt=True)
        self.assertEqual(sent, [False, True])
        self.assertTrue(profiles.QWEN4_SSD.prompt_reuse)
        self.assertTrue(profiles.GENERIC.prompt_reuse)

    def test_system_prompt_is_stable_across_turns(self):
        # A changing system prompt defeats server-side prefix reuse on every follow-up.
        systems = []

        def fake_stream(port, alias, payload, **kwargs):
            systems.append(payload["messages"][0]["content"])
            return Mock(finish="stop", text="ok", tool_calls=(), input_tokens=1, output_tokens=1,
                        decode_tps=None, predicted_ms=None)
        s = cv.ConversationSession()
        with patch.object(turn, "_stream_completion", side_effect=fake_stream), \
                patch.object(turn, "_count_context_tokens", return_value=10):
            for prompt in ("hi", "and then?"):
                context = s.begin()
                reply = turn.stream_chat(1, "a", prompt, context=context)
                s.commit(context, prompt, reply.text, finish=reply.finish)
        self.assertEqual(len(s.state.turns), 2)
        self.assertEqual(systems[0], systems[1])
        self.assertIn("Previous exchanges are conversation history", systems[0])

    def test_current_information_requests_use_one_offline_completion(self):
        def fake_stream(port, alias, payload, **kwargs):
            self.assertNotIn("tools", payload)
            self.assertNotIn("parallel_tool_calls", payload)
            self.assertEqual(payload["tool_choice"], "none")
            self.assertFalse(kwargs["allow_tool_calls"])
            self.assertIn("cannot access or verify live external information", payload["messages"][0]["content"])
            return Mock(finish="stop", text="I cannot verify today's news.", input_tokens=1,
                        output_tokens=1, decode_tps=None)
        with patch.object(turn, "_stream_completion", side_effect=fake_stream) as completion:
            turn.stream_chat(1, "a", "What is today's news?")
        completion.assert_called_once()


class DefaultOfferTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        models = self.root / "models"
        models.mkdir()
        for name in (registry.ADVANCED_MODEL, registry.ADVANCED_MODEL.replace("00001-of", "00002-of"),
                     registry.DEFAULT_MODEL):
            gguf_with_arch(models / name, None)
        registry._save_model_settings(registry.ModelSettings(registry.ADVANCED_MODEL))

    def run_with(self, offer):
        started = []

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            started.append(settings.model)
            if settings.model == registry.ADVANCED_MODEL:
                raise errors.RavenError("advanced failed")
            yield RunningServer((1, "alias", Mock(), "Default"), profiles.for_settings(settings))
        with patch.object(model_manager, "_managed_server_locked", side_effect=launch), \
                patch.object(model_manager, "_runtime_capabilities", return_value=control.ModelCapabilities()):
            try:
                with model_manager.managed_models(offer_default=offer) as manager:
                    return started, manager.settings.model
            except errors.RavenError as error:
                return started, str(error)

    def test_advanced_failure_offers_default_and_never_falls_back_silently(self):
        self.assertEqual(self.run_with(None), ([registry.ADVANCED_MODEL], "advanced failed"))
        self.assertEqual(self.run_with(lambda e: False), ([registry.ADVANCED_MODEL], "advanced failed"))
        asked = []
        started, active = self.run_with(lambda e: asked.append(str(e)) or True)
        self.assertEqual(asked, ["advanced failed"])
        self.assertEqual(started, [registry.ADVANCED_MODEL, registry.DEFAULT_MODEL])
        self.assertEqual(active, registry.DEFAULT_MODEL)
        # The saved selection is unchanged: Default was for this session only.
        self.assertEqual(registry._load_model_settings(self.root).model, registry.ADVANCED_MODEL)


if __name__ == "__main__":
    unittest.main()
