"""`python run.py` as the single setup and start command: readiness, consent, partial setup and offline starts."""
from contextlib import ExitStack, nullcontext, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven.cli import main
from raven import app, paths
from raven.errors import RavenError
from raven.models import registry
from raven.setup import assets, download, readiness

_MODEL = b"GGUF" + struct.pack("<IQQ", 3, 0, 0) + b"default-weights" * 64
_EXE = paths._executable_path().name


def _runtime_archive(tag: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        script = f"#!/bin/sh\n# {tag}\n".encode()
        info = tarfile.TarInfo(f"build/bin/{_EXE}")
        info.size, info.mode = len(script), 0o755
        archive.addfile(info, io.BytesIO(script))
    return buffer.getvalue()


_BASE = _runtime_archive("base")
_OPTIMIZED = _runtime_archive("optimized")


class _Response(io.BytesIO):
    def __init__(self, data: bytes, url: str, *, status: int = 200, headers: dict | None = None, fail_after=None):
        super().__init__(data)
        self.status, self._url, self._fail_after = status, url, fail_after
        self.headers = headers or {"Content-Length": str(len(data))}

    def read(self, size=-1):
        if self._fail_after is not None and self.tell() >= self._fail_after:
            raise KeyboardInterrupt  # Ctrl+C in the middle of the model download
        return super().read(size if self._fail_after is None else min(size, self._fail_after))

    def geturl(self):
        return self._url

    def __exit__(self, *_):
        self.close()
        return False


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        # Kapitsa depends on the host's macOS release; tests/test_kapitsa.py covers its offer.
        self.enterContext(patch("raven.engine.kapitsa.supported_host", return_value=False))
        self.models = self.root / "models"
        self.requests: list[tuple[str, str | None]] = []
        self.interrupt_model_at: int | None = None
        self.tui_ready = False
        self.pyflakes_ready = True  # cases below that need it say so
        key = assets._normalize_platform()
        base_name, opt_name = "llama-test-base.tar.gz", "llama-test-optimized.tar.gz"
        self.urls = {f"{assets.LLAMA_BASE_URL}/{base_name}": _BASE,
                     assets.release_url(assets.OPTIMIZED_TAG, opt_name): _OPTIMIZED,
                     assets.MODEL_URL: _MODEL}
        sha = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731
        for patcher in (
            patch.object(paths, "_ROOT", self.root),
            patch.dict(assets.LLAMA_ASSETS, {key: (base_name, sha(_BASE), len(_BASE))}),
            patch.dict(assets.OPTIMIZED_ASSETS, {key: (opt_name, sha(_OPTIMIZED), len(_OPTIMIZED))}, clear=True),
            patch("raven.setup.provision.MODEL_SHA256", sha(_MODEL)),
            patch("raven.setup.provision.MODEL_SIZE", len(_MODEL)),
            patch.object(readiness, "MODEL_SIZE", len(_MODEL)),
            patch.object(download._OPENER, "open", side_effect=self.serve),
            patch.object(readiness, "_load_tui", side_effect=self.load_tui),
            patch.object(readiness, "_install_tui_locked", side_effect=self.install_tui),
            patch.object(readiness, "_pyflakes_available", side_effect=lambda: self.pyflakes_ready),
            patch.object(readiness, "_install_pyflakes_optional", side_effect=self.install_pyflakes),
            patch.object(readiness, "documents_available", return_value=True),
            patch.object(readiness, "_install_documents_optional", side_effect=AssertionError("pip used")),
        ):
            self.enterContext(patcher)

    # -- fakes ---------------------------------------------------------------------------------
    def serve(self, request, timeout=None):
        url, offset = request.full_url, request.get_header("Range")
        self.requests.append((url, offset))
        data = self.urls[url]
        if offset:
            start = int(offset.removeprefix("bytes=").rstrip("-"))
            body = data[start:]
            return _Response(body, url, status=206, headers={
                "Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}", "Content-Length": str(len(body))})
        fail = self.interrupt_model_at if url == assets.MODEL_URL else None
        return _Response(data, url, fail_after=fail)

    def load_tui(self):
        if not self.tui_ready:
            raise RavenError("Terminal UI dependency is missing.")

    def install_tui(self, _root):
        self.requests.append(("pypi:prompt_toolkit", None))
        self.tui_ready = True

    def install_pyflakes(self, _root):
        self.requests.append(("pypi:pyflakes", None))
        self.pyflakes_ready = True

    def offline(self):
        """Any network attempt, prompt or package install fails the test."""
        stack = ExitStack()
        stack.enter_context(patch.object(download._OPENER, "open", side_effect=AssertionError("network used")))
        stack.enter_context(patch.object(readiness, "_install_tui_locked", side_effect=AssertionError("pip used")))
        stack.enter_context(patch.object(readiness, "_install_pyflakes_optional", side_effect=AssertionError("pip")))
        stack.enter_context(patch("builtins.input", side_effect=AssertionError("prompted")))
        return stack

    def write_model(self, name: str, data: bytes = _MODEL) -> Path:
        self.models.mkdir(exist_ok=True)
        (self.models / name).write_bytes(data)
        return self.models / name

    def install_runtime(self):
        executable = self.root / paths._executable_path()
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("#!/bin/sh\n")
        executable.chmod(0o755)

    def save(self, model: str):
        (self.root / ".raven").mkdir(exist_ok=True)
        (self.root / ".raven/config.json").write_text(json.dumps({"model": model, "reasoning": "off"}))

    def start(self, argv=(), *, answer="y", interactive=True, tui=True):
        """CLI with the model lifecycle and the interface mocked; returns (status, stderr, ui)."""
        ui, entered = Mock(return_value=0), []

        def models(**_kwargs):
            with paths.workspace_lock():  # setup released the lock before the server lifecycle
                entered.append(True)
            return nullcontext(Mock(runtime=(1, "alias", Mock(), "model"), take_notice=Mock(return_value="")))

        err = io.StringIO()
        with (redirect_stdout(io.StringIO()), redirect_stderr(err),
              patch.object(app, "_interactive_terminal", return_value=interactive and tui),
              patch("sys.stdin.isatty", return_value=interactive), patch("sys.stdout.isatty", return_value=interactive),
              patch.object(app, "_load_tui"), patch.object(app, "managed_models", side_effect=models),
              patch.object(app, "_tui", ui), patch.object(app, "_plain_interactive", ui),
              patch("builtins.input", return_value=answer) if answer is not None else nullcontext()):
            # The full first-run installer is now explicitly selected.
            status = main(list(argv) or (["--setup"] if interactive else []))
        self.assertEqual(bool(entered), ui.called)
        return status, err.getvalue(), ui

    # -- cases ---------------------------------------------------------------------------------
    def test_model_command_provisions_only_inference_and_continues(self):
        from raven.peers.console import Peers
        from raven.models.manager import managed_models
        with (patch("raven.peers.console.interactive", return_value=True),
              managed_models(deferred=True) as manager):
            ui = Peers(manager, lambda message: None)
            question = ui.handle("/model")
            self.assertIn("Qwen3.5-4B", question)
            self.assertIn("b13041", question)
            self.assertNotIn("Office", question)
            self.assertEqual(self.requests, [])
            with patch.object(manager, "ensure_local", side_effect=lambda *a, **kw: setattr(
                    manager, "runtime", (1, "local", Mock(), "Default"))) as activate:
                self.assertIn("Default ready", ui.handle("y"))
                activate.assert_called_once()
                self.assertEqual(manager.settings.model, registry.DEFAULT_MODEL)
                self.assertEqual([url for url, _ in self.requests], list(self.urls))
                self.assertFalse(self.tui_ready)

    def test_model_command_interruption_returns_to_terminal_and_resumes(self):
        from raven.peers.console import Peers
        from raven.models.manager import managed_models
        self.install_runtime()
        self.interrupt_model_at = 200
        with (patch("raven.peers.console.interactive", return_value=True),
              managed_models(deferred=True) as manager):
            ui = Peers(manager, lambda message: None)
            ui.handle("/model")
            self.assertIn("Cancelled", ui.handle("y"))
            self.assertIsNone(manager.runtime)
            self.assertIn("Offline", ui.handle("/friends"))
            self.interrupt_model_at = None
            ui.handle("/model")
            with patch.object(manager, "ensure_local", side_effect=RavenError("memory pressure")):
                self.assertIn("memory pressure", ui.handle("y"))
            self.assertIn("Offline", ui.handle("/compute"))
            self.assertEqual(self.requests[-1], (assets.MODEL_URL, "bytes=200-"))
            self.assertEqual((self.models / registry.DEFAULT_MODEL).read_bytes(), _MODEL)

    def test_fresh_clone_sets_up_once_then_starts_and_second_start_is_offline(self):
        self.assertEqual(readiness.assess(tui=True).keys, {"runtime", "optimized", "tui", "model"})
        with patch("builtins.input", return_value="y") as ask:
            status, err, ui = self.start(answer=None)
        self.assertEqual((status, ask.call_count), (0, 1))
        ui.assert_called_once()  # same invocation went straight into Raven
        self.assertIn("Default model Qwen3.5-4B Q4_K_M", err)
        self.assertIn("Setup complete", err)
        self.assertEqual((self.models / registry.DEFAULT_MODEL).read_bytes(), _MODEL)
        self.assertTrue((self.root / "bin/llama-b13368" / _EXE).is_file())
        self.assertFalse(list(self.models.glob("*.part")))
        with self.offline():
            status, _, ui = self.start(answer=None)
        self.assertEqual(status, 0)
        ui.assert_called_once()

    def test_optional_pyflakes_joins_needed_setup_only(self):
        self.pyflakes_ready = False
        self.install_runtime()
        self.tui_ready = True
        self.write_model(registry.DEFAULT_MODEL)
        # A ready installation without Pyflakes starts unasked; only an explicit --setup offers it.
        self.assertTrue(readiness.assess(tui=True).ready)
        self.assertEqual(readiness.assess(tui=True, explicit=True).keys, {"pyflakes"})
        status, err, ui = self.start(answer="n")
        self.assertEqual((status, ui.called, self.requests), (0, True, []), err)
        self.assertIn("Optional components skipped", err)
        self.tui_ready = False
        plan = readiness.assess(tui=True)
        self.assertEqual(plan.keys, {"tui", "pyflakes"})
        self.assertTrue(next(s for s in plan.steps if s.key == "pyflakes").optional)
        status, err, _ = self.start()
        self.assertEqual(status, 0, err)
        self.assertIn("Pyflakes 3.4.0 for Python name checks (optional)", err)
        self.assertEqual(self.requests, [("pypi:prompt_toolkit", None), ("pypi:pyflakes", None)])

        self.pyflakes_ready, self.tui_ready = False, False  # a failed optional install never blocks Raven
        with patch.object(readiness, "_install_pyflakes_optional"):
            self.assertEqual(self.start()[0], 0)
        self.assertFalse(self.pyflakes_ready)
        self.assertTrue(readiness.assess(tui=True).ready)  # and later starts do not retry it

    def test_optional_documents_are_disclosed_and_only_join_consented_setup(self):
        with (patch.object(readiness, "documents_available", return_value=False),
              patch.object(readiness, "_install_documents_optional") as install):
            self.assertIn("documents", readiness.assess(tui=True).keys)
            status, err, _ = self.start(answer="n")
            self.assertEqual(status, 1)
            self.assertIn("Office and PDF support (optional)", err)
            install.assert_not_called()
            self.assertEqual(self.start()[0], 0)
            install.assert_called_once_with(self.root)
            self.assertTrue(readiness.assess(tui=True).ready)  # automatic starts never re-ask
            self.assertEqual(readiness.assess(tui=True, explicit=True).keys, {"documents"})

    def test_declined_setup_downloads_nothing(self):
        status, err, ui = self.start(answer="n")
        self.assertEqual(status, 1)
        self.assertIn("nothing was downloaded", err)
        self.assertEqual((self.requests, ui.called), ([], False))

    def test_only_missing_tui_installs_only_tui_and_plain_mode_needs_nothing(self):
        self.install_runtime()
        self.write_model(registry.DEFAULT_MODEL)
        self.assertTrue(readiness.assess(tui=False).ready)
        self.assertEqual(readiness.assess(tui=True).keys, {"tui"})
        status, _, ui = self.start()
        self.assertEqual((status, self.requests), (0, [("pypi:prompt_toolkit", None)]))
        with self.offline():  # TERM=dumb style plain chat never needed the dependency
            self.tui_ready = False
            self.assertEqual(self.start(answer=None, tui=False)[0], 0)

    def test_saved_ora_without_default_is_kept_even_when_runtime_is_reinstalled(self):
        for shard in (1, 2):
            self.write_model(f"Qwen4-35B-A3B-Ora-2.6bpw-0000{shard}-of-00002.gguf")
        self.save(registry.ADVANCED_MODEL)
        self.tui_ready = True
        self.assertEqual(readiness.assess(tui=True).keys, {"runtime", "optimized"})
        status, err, ui = self.start()
        self.assertEqual(status, 0, err)
        self.assertNotIn(assets.MODEL_URL, [url for url, _ in self.requests])
        self.assertFalse((self.models / registry.DEFAULT_MODEL).exists())
        self.assertEqual(registry._saved_settings().model, registry.ADVANCED_MODEL)

    def test_valid_custom_without_default_is_ready(self):
        self.install_runtime()
        self.write_model("Custom-1B.gguf")
        self.save("Custom-1B.gguf")
        self.tui_ready = True
        with self.offline():
            self.assertEqual(self.start(answer=None)[0], 0)

    def test_broken_saved_choices_are_explained_and_kept_without_downloads(self):
        self.install_runtime()
        self.tui_ready = True
        self.write_model("Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf")
        self.save(registry.ADVANCED_MODEL)
        config = (self.root / ".raven/config.json").read_bytes()
        with self.offline():
            status, err, ui = self.start(answer=None)
        self.assertEqual((status, ui.called), (1, False))
        self.assertIn("1 of 2 GGUF shards", err)
        self.assertIn("did not change your selection", err)
        self.assertEqual((self.root / ".raven/config.json").read_bytes(), config)

        self.write_model("Custom-1B.gguf", b"not a gguf file at all.....")
        self.save("Custom-1B.gguf")
        with self.offline():
            status, err, _ = self.start(answer=None)
        self.assertEqual(status, 1)
        self.assertIn("Invalid or corrupted GGUF", err)

        self.save("Missing.gguf")  # gone without anything to fall back to: no Default download
        (self.models / "Custom-1B.gguf").unlink()
        (self.models / "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf").unlink()
        with self.offline():
            status, err, _ = self.start(answer=None)
        self.assertIn("Missing.gguf is not available", err)

    def test_damaged_default_offers_default_repair_only(self):
        self.install_runtime()
        self.tui_ready = True
        self.write_model("Custom-1B.gguf")
        damaged = self.write_model(registry.DEFAULT_MODEL, _MODEL[:-7])
        plan = readiness.assess(tui=True)
        self.assertEqual(plan.keys, {"repair"})
        status, err, _ = self.start()
        self.assertEqual(status, 0, err)
        self.assertEqual(damaged.read_bytes(), _MODEL)
        self.assertEqual([url for url, _ in self.requests], [assets.MODEL_URL])
        self.assertTrue((self.models / "Custom-1B.gguf").is_file())

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "POSIX permissions")
    def test_unreadable_default_is_a_permission_diagnosis_not_damage(self):
        self.install_runtime()
        self.tui_ready = True
        model = self.write_model(registry.DEFAULT_MODEL)
        model.chmod(0)
        self.addCleanup(model.chmod, 0o600)
        with self.offline():
            status, err, _ = self.start(answer=None)
        self.assertEqual(status, 1)
        self.assertIn("permission denied", err)

    def test_interrupted_download_resumes_on_retry(self):
        self.install_runtime()
        self.tui_ready = True
        self.interrupt_model_at = 200
        status, err, ui = self.start()
        self.assertEqual((status, ui.called), (130, False))
        part = self.models / (registry.DEFAULT_MODEL + ".part")
        self.assertEqual(part.read_bytes(), _MODEL[:200])
        self.assertFalse((self.models / registry.DEFAULT_MODEL).exists())
        self.interrupt_model_at = None
        status, err, ui = self.start()
        self.assertEqual(status, 0, err)
        self.assertIn("resumes from 200 B", err)
        self.assertEqual(self.requests[-1], (assets.MODEL_URL, "bytes=200-"))
        self.assertEqual((self.models / registry.DEFAULT_MODEL).read_bytes(), _MODEL)
        self.assertFalse(part.exists())

    def test_concurrent_invocation_is_refused_and_finished_work_is_not_repeated(self):
        self.install_runtime()
        self.tui_ready = True
        with paths.workspace_lock():  # another run.py is setting up or running
            status, err, _ = self.start()
        self.assertEqual(status, 1)
        self.assertIn("Another Raven session or setup is running", err)
        self.assertEqual(self.requests, [])

        def other_finishes(_prompt):  # the other invocation completes while this one waits for consent
            self.write_model(registry.DEFAULT_MODEL)
            return "y"
        with patch("builtins.input", side_effect=other_finishes):
            status, err, ui = self.start(answer=None)
        self.assertEqual((status, self.requests), (0, []))
        ui.assert_called_once()

    def test_help_invalid_arguments_and_pipes_never_set_up(self):
        with patch.object(app, "prepare") as prepare:
            for argv in (["--help"], ["--max-tokens", "0"], ["--csv"]):
                with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                        patch("sys.stdin.isatty", return_value=True), self.assertRaises(SystemExit):
                    main(argv)
            prepare.assert_not_called()
        for argv in (["--csv", "total"], ["--edit", "fix"], ["Hello"], []):
            stdin = io.TextIOWrapper(io.BytesIO(b"a,b\n1,2\n"))
            with self.subTest(argv=argv), self.offline(), patch("sys.stdin", stdin), \
                    patch.object(app, "managed_server", side_effect=AssertionError("server")), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(argv), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("from an interactive terminal", err.getvalue())
            self.assertEqual(stdin.buffer.tell(), 0)  # piped input is left unread
        self.assertFalse((self.root / "bin").exists())


if __name__ == "__main__":
    unittest.main()
