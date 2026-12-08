from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
from pathlib import Path
import struct
import tarfile
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
import urllib.request
import zipfile

import install
from raven.setup import installer, assets, download, archive, dependencies
from raven.paths import workspace_lock
from raven.tui import dependencies as tui_dependencies
from raven.tools import config as search_config


def _fake_gguf(payload: bytes = b"") -> bytes:
    return b"GGUF" + struct.pack("<IQQ", 3, 0, 0) + payload


class _FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, *, status: int = 200, url: str = "https://example.invalid/asset",
                 headers: dict[str, str] | None = None):
        super().__init__(data)
        self.status = status
        self._url = url
        self.headers = {"Content-Length": str(len(data))} if headers is None else dict(headers)

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
        return False


def _make_tar_gz(entries: dict[str, bytes], symlinks: dict[str, str] | None = None,
                 hardlinks: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o755 if name.endswith("llama-server") else 0o644
            tf.addfile(info, io.BytesIO(content))
        for name, target in (symlinks or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)
        for name, target in (hardlinks or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.LNKTYPE
            info.linkname = target
            tf.addfile(info)
    return buf.getvalue()


def _make_zip(entries: dict[str, bytes], symlinks: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, target)
    return buf.getvalue()


class InstallTests(unittest.TestCase):
    def test_platform_asset_resolves_all_supported_platforms_and_rejects_unknown(self):
        cases = (
            ("Darwin", "arm64", "bin-macos-arm64.tar.gz", "llama-server"),
            ("Darwin", "x86_64", "bin-macos-x64.tar.gz", "llama-server"),
            ("Linux", "x86_64", "bin-ubuntu-x64.tar.gz", "llama-server"),
            ("Linux", "aarch64", "bin-ubuntu-arm64.tar.gz", "llama-server"),
            ("Windows", "AMD64", "bin-win-cpu-x64.zip", "llama-server.exe"),
            ("Windows", "ARM64", "bin-win-cpu-arm64.zip", "llama-server.exe"),
        )
        for system, machine, suffix, exe in cases:
            with self.subTest(system=system, machine=machine):
                name, sha, size, resolved_exe = assets.platform_asset(system, machine)
                self.assertTrue(name.endswith(suffix))
                self.assertEqual(len(sha), 64)
                self.assertGreater(size, 0)
                self.assertEqual(resolved_exe, exe)
        with self.assertRaisesRegex(RuntimeError, "Unsupported platform"):
            assets.platform_asset("FreeBSD", "x86_64")

    def test_dry_run_prints_plan_without_writing_files(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with redirect_stdout(io.StringIO()) as out:
            exe, model = installer.install(root, dry_run=True, system="Linux", machine="x86_64")
        self.assertEqual(exe, root / "bin/llama/llama-server")
        self.assertEqual(model, root / "models" / assets.MODEL_FILE)
        self.assertIn("bin-ubuntu-x64.tar.gz", out.getvalue())
        self.assertIn(assets.MODEL_SHA256, out.getvalue())
        self.assertIn(f"prompt_toolkit=={tui_dependencies._TUI_VERSION}", out.getvalue())
        self.assertIn(f"ddgs=={search_config._SEARCH_VERSION}", out.getvalue())
        self.assertFalse((root / "bin").exists())
        self.assertFalse((root / "models").exists())
        self.assertFalse((root / ".raven").exists())

    def test_install_downloads_verifies_extracts_and_is_idempotent(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz(
            {
                "llama-b13041/llama-server": b"#!/bin/sh\necho ok\n",
                "llama-b13041/libggml.1.dylib": b"lib",
            },
            symlinks={"llama-b13041/libggml.dylib": "libggml.1.dylib"},
        )
        model_bytes = _fake_gguf(b"weights")
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        model_sha = hashlib.sha256(model_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{assets.LLAMA_BASE_URL}/{asset_name}"
        blobs = {asset_url: tar_bytes, assets.MODEL_URL: model_bytes}
        calls = []

        def fake_open(request, timeout=60):
            calls.append((request.full_url, request.get_header("Range")))
            return _FakeResponse(blobs[request.full_url], url=request.full_url)

        with (
            patch.dict(assets.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(installer, "MODEL_SHA256", model_sha),
            patch.object(installer, "MODEL_SIZE", len(model_bytes)),
            patch.object(download._OPENER, "open", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = installer.install(root, system="Darwin", machine="arm64")
            self.assertTrue(exe.is_file())
            self.assertTrue((root / "bin/llama/libggml.dylib").is_symlink())
            self.assertEqual(model.read_bytes(), model_bytes)
            self.assertEqual(len(calls), 2)

            # Second run verifies existing default model size & SHA-256 without re-downloading.
            installer.install(root, system="Darwin", machine="arm64")
            self.assertEqual(len(calls), 2)

    def test_existing_default_model_verifies_sha256_on_same_size_and_force_clears_stale_part(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz({"llama-b13041/llama-server": b"#!/bin/sh\necho ok\n"})
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{assets.LLAMA_BASE_URL}/{asset_name}"

        # Same exact byte length so SHA-256 verification (not size check) must catch corruption.
        good_model = _fake_gguf(b"good-weights")
        bad_same_size = _fake_gguf(b"bad!-weights")
        self.assertEqual(len(good_model), len(bad_same_size))
        good_sha = hashlib.sha256(good_model).hexdigest()

        default_path = root / "models" / assets.MODEL_FILE
        default_path.parent.mkdir(parents=True)
        default_path.write_bytes(bad_same_size)
        stale_part = default_path.with_name(default_path.name + ".part")
        stale_part.write_bytes(b"STALE_PART")

        blobs = {asset_url: tar_bytes, assets.MODEL_URL: good_model}
        observed_ranges = []

        def fake_open(req, timeout=60):
            observed_ranges.append((req.full_url, req.get_header("Range")))
            return _FakeResponse(blobs[req.full_url], url=req.full_url)

        with (
            patch.dict(assets.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(installer, "MODEL_SHA256", good_sha),
            patch.object(installer, "MODEL_SIZE", len(good_model)),
            patch.object(download._OPENER, "open", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(RuntimeError, "failed integrity check"):
                installer.install(root, system="Darwin", machine="arm64")
            self.assertEqual(default_path.read_bytes(), bad_same_size)

            # --force clears stale .part and downloads fresh without sending Range.
            observed_ranges.clear()
            _, repaired = installer.install(root, force=True, system="Darwin", machine="arm64")
            self.assertEqual(repaired, default_path)
            self.assertEqual(repaired.read_bytes(), good_model)
            self.assertEqual(observed_ranges, [(asset_url, None), (assets.MODEL_URL, None)])

    def test_custom_gguf_accepted_preserved_on_force_and_invalid_or_multiple_rejected(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        outside = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz({"llama-b13041/llama-server": b"#!/bin/sh\necho ok\n"})
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{assets.LLAMA_BASE_URL}/{asset_name}"

        models_dir = root / "models"
        models_dir.mkdir(parents=True)
        custom = models_dir / "custom-model.gguf"
        custom_bytes = _fake_gguf(b"custom")
        custom.write_bytes(custom_bytes)

        calls = []

        def fake_open(request, timeout=60):
            calls.append(request.full_url)
            return _FakeResponse(tar_bytes, url=request.full_url)

        with (
            patch.dict(assets.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(download._OPENER, "open", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            _, model = installer.install(root, system="Darwin", machine="arm64")
            self.assertEqual(model, custom)
            self.assertEqual(calls, [asset_url])

            # --force reinstalls runtime but preserves custom GGUF untouched without downloading a second model.
            _, model_forced = installer.install(root, force=True, system="Darwin", machine="arm64")
            self.assertEqual(model_forced, custom)
            self.assertEqual(custom.read_bytes(), custom_bytes)
            self.assertEqual(calls, [asset_url, asset_url])

            # Additional local GGUFs are preserved without another download.
            extra = models_dir / "second.gguf"
            extra_bytes = _fake_gguf(b"second")
            extra.write_bytes(extra_bytes)
            _, selected = installer.install(root, system="Darwin", machine="arm64")
            self.assertEqual(selected, custom)
            self.assertEqual(extra.read_bytes(), extra_bytes)
            self.assertEqual(calls, [asset_url, asset_url])
            extra.unlink()

            # Invalid custom GGUF fails clearly without deleting it or giving a misleading --force hint.
            custom.write_bytes(b"NOT_A_GGUF_FILE")
            with self.assertRaises(RuntimeError) as ctx:
                installer.install(root, system="Darwin", machine="arm64")
            self.assertIn("Invalid or corrupted GGUF", str(ctx.exception))
            self.assertNotIn("--force", str(ctx.exception))
            self.assertEqual(custom.read_bytes(), b"NOT_A_GGUF_FILE")
            custom.unlink()

            # Escaping symlink is rejected.
            escaped = outside / "outside.gguf"
            escaped.write_bytes(_fake_gguf(b"escaped"))
            (models_dir / "link.gguf").symlink_to(escaped)
            with self.assertRaisesRegex(RuntimeError, "outside Raven"):
                installer.install(root, system="Darwin", machine="arm64")

    def test_install_extracts_flat_windows_zip_archive(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        zip_bytes = _make_zip({"llama-server.exe": b"MZ-fake", "ggml.dll": b"dll-bytes"})
        model_bytes = _fake_gguf(b"win")
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        model_sha = hashlib.sha256(model_bytes).hexdigest()
        asset_name = "llama-test-win-cpu-x64.zip"
        blobs = {f"{assets.LLAMA_BASE_URL}/{asset_name}": zip_bytes, assets.MODEL_URL: model_bytes}

        with (
            patch.dict(assets.LLAMA_ASSETS, {("windows", "x86_64"): (asset_name, zip_sha, len(zip_bytes))}),
            patch.object(installer, "MODEL_SHA256", model_sha),
            patch.object(installer, "MODEL_SIZE", len(model_bytes)),
            patch.object(download._OPENER, "open", side_effect=lambda req, timeout=60: _FakeResponse(blobs[req.full_url], url=req.full_url)),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = installer.install(root, system="Windows", machine="AMD64")
        self.assertEqual(exe, root / "bin/llama/llama-server.exe")
        self.assertEqual(exe.read_bytes(), b"MZ-fake")
        self.assertEqual((root / "bin/llama/ggml.dll").read_bytes(), b"dll-bytes")
        self.assertEqual(model.read_bytes(), model_bytes)

    def test_download_resume_validation_checksum_and_https(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        payload = b"0123456789abcdef"
        sha = hashlib.sha256(payload).hexdigest()
        dest = root / "models/model.gguf"
        dest.parent.mkdir(parents=True)
        dest.with_name(dest.name + ".part").write_bytes(payload[:6])

        observed_ranges = []

        def resume_open(request, timeout=60):
            rng = request.get_header("Range")
            observed_ranges.append(rng)
            self.assertEqual(rng, "bytes=6-")
            return _FakeResponse(
                payload[6:],
                status=206,
                headers={"Content-Length": str(len(payload) - 6), "Content-Range": f"bytes 6-15/{len(payload)}"},
            )

        with patch.object(download._OPENER, "open", side_effect=resume_open), redirect_stderr(io.StringIO()):
            download._download("https://example.invalid/model.gguf", dest, sha, len(payload))
        self.assertEqual(observed_ranges, ["bytes=6-"])
        self.assertEqual(dest.read_bytes(), payload)

        # Mismatched or missing Content-Range on 206 resume fails closed.
        for cr_headers in ({"Content-Range": "bytes 0-15/16"}, {},
                           {"Content-Range": "bytes 6-15/17"},
                           {"Content-Range": "bytes 6-15/16", "Content-Length": "9"},
                           {"Content-Range": "bytes 6-14/16"}):
            bad_resume = root / "models/bad_resume.gguf"
            bad_resume.with_name(bad_resume.name + ".part").write_bytes(payload[:6])
            with (
                patch.object(download._OPENER, "open", return_value=_FakeResponse(payload[6:], status=206, headers=cr_headers)),
                redirect_stderr(io.StringIO()),
                self.assertRaisesRegex(RuntimeError, "Invalid resume Content-Range"),
            ):
                download._download("https://example.invalid/bad_resume.gguf", bad_resume, sha, len(payload))

        # Bad checksum removes .part and destination.
        bad_dest = root / "models/bad.gguf"
        with (
            patch.object(download._OPENER, "open", return_value=_FakeResponse(b"corrupted")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"),
        ):
            download._download("https://example.invalid/bad.gguf", bad_dest, sha, 9)
        self.assertFalse(bad_dest.exists())
        self.assertFalse(bad_dest.with_name(bad_dest.name + ".part").exists())

        # Non-HTTPS URL rejected before connecting.
        with self.assertRaisesRegex(RuntimeError, "non-HTTPS"):
            download._download("http://example.invalid/model.gguf", bad_dest, sha)

    def test_insecure_https_redirect_is_rejected_before_contacting_http_target(self):
        hits = []
        redirect_body = io.BytesIO(b"")

        class TrapHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                return

            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"should-never-be-contacted")

        with HTTPServer(("127.0.0.1", 0), TrapHandler) as trap:
            thread = Thread(target=trap.serve_forever, daemon=True)
            thread.start()
            try:
                insecure_target = f"http://127.0.0.1:{trap.server_port}/evil.gguf"

                class FakeHTTPSRedirect(urllib.request.HTTPSHandler):
                    def https_open(self, req):
                        headers = Message()
                        headers["Location"] = insecure_target
                        resp = urllib.response.addinfourl(redirect_body, headers, req.full_url, code=302)
                        resp.msg = "Found"
                        return resp

                opener = urllib.request.build_opener(FakeHTTPSRedirect, download._HTTPSOnlyRedirectHandler)
                root = Path(self.enterContext(TemporaryDirectory())).resolve()
                with (
                    patch.object(download, "_OPENER", opener),
                    redirect_stderr(io.StringIO()),
                    self.assertRaisesRegex(RuntimeError, "Refusing redirect to non-HTTPS"),
                ):
                    download._download("https://example.invalid/start", root / "out.bin", "0" * 64, 10)
            finally:
                trap.shutdown()
                thread.join()

        self.assertEqual(hits, [])
        self.assertTrue(redirect_body.closed)

        # Confirm an HTTPS -> HTTPS redirect is still permitted.
        payload = b"redirected-https-ok"
        sha = hashlib.sha256(payload).hexdigest()

        class FakeHTTPSChain(urllib.request.HTTPSHandler):
            def https_open(self, req):
                if req.full_url.endswith("/start"):
                    headers = Message()
                    headers["Location"] = "https://cdn.example.invalid/final"
                    resp = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, code=302)
                    resp.msg = "Found"
                    return resp
                headers = Message()
                headers["Content-Length"] = str(len(payload))
                resp = urllib.response.addinfourl(io.BytesIO(payload), headers, req.full_url, code=200)
                resp.msg = "OK"
                return resp

        opener = urllib.request.build_opener(FakeHTTPSChain, download._HTTPSOnlyRedirectHandler)
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch.object(download, "_OPENER", opener), redirect_stderr(io.StringIO()):
            out = download._download("https://example.invalid/start", root / "ok.bin", sha, len(payload))
        self.assertEqual(out.read_bytes(), payload)

    def test_safe_extract_rejects_corrupt_traversal_symlinks_hardlinks_and_preserves_rollback(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        # Corrupt zip raises RuntimeError (not uncaught BadZipFile).
        corrupt_zip = root / "corrupt.zip"
        corrupt_zip.write_bytes(b"not-a-zip")
        with self.assertRaisesRegex(RuntimeError, "invalid zip archive"):
            archive._safe_extract_zip(corrupt_zip, root / "out_zip")

        # Zip path traversal, Windows drive escape, and zip symlink are rejected.
        for bad_name, content, symlinks in (
            ("../escape.txt", b"nope", None),
            ("C:escape.txt", b"nope", None),
            ("ok.txt", b"ok", {"link": "../outside"}),
        ):
            bad_zip = root / "bad.zip"
            bad_zip.write_bytes(_make_zip({bad_name: content}, symlinks=symlinks))
            with self.assertRaises(RuntimeError):
                archive._safe_extract_zip(bad_zip, root / "out_zip")

        # Tar traversal, escaping symlink, and escaping hardlink are rejected by PEP 706 filter="data".
        for archive_bytes in (
            _make_tar_gz({"../escape.txt": b"nope"}),
            _make_tar_gz({"ok.txt": b"ok"}, symlinks={"bad_sym": "../../etc/passwd"}),
            _make_tar_gz({"ok.txt": b"ok"}, hardlinks={"bad_lnk": "../../etc/passwd"}),
        ):
            bad_tar = root / "bad.tar.gz"
            bad_tar.write_bytes(archive_bytes)
            with self.assertRaises(RuntimeError):
                archive._safe_extract_tar(bad_tar, root / "out_tar")
        self.assertFalse((root / "escape.txt").exists())

        # Atomic replacement rolls back existing runtime if move fails.
        llama_dir = root / "bin/llama"
        llama_dir.mkdir(parents=True)
        (llama_dir / "llama-server").write_text("previous-working-runtime")
        good_tar = root / "good.tar.gz"
        good_tar.write_bytes(_make_tar_gz({"llama-b13041/llama-server": b"new-runtime"}))
        with (
            patch.object(archive.shutil, "move", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            archive._extract_llama(good_tar, llama_dir, "llama-server", {"tag": "test"})
        self.assertEqual((llama_dir / "llama-server").read_text(), "previous-working-runtime")

    def test_concurrent_workspace_lock_blocks_destructive_install(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with (
            patch.object(download._OPENER, "open", side_effect=AssertionError("unexpected network call")),
            workspace_lock(root),
            self.assertRaisesRegex(RuntimeError, "currently running or installing"),
        ):
            installer.install(root, system="Darwin", machine="arm64")

    def test_tui_dependency_install_is_local_and_idempotent(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def fake_pip(command, **kwargs):
            target = Path(command[command.index("--target") + 1])
            for package in ("prompt_toolkit", "wcwidth"):
                (target / package).mkdir()
                (target / package / "__init__.py").write_text("", encoding="utf-8")
            self.assertIn("prompt_toolkit==3.0.52", command)
            self.assertIn("https://pypi.org/simple", command)
            self.assertTrue(kwargs["check"])

        with patch("raven.setup.dependencies.subprocess.run", side_effect=fake_pip) as pip:
            dependencies._install_tui(root)
            dependencies._install_tui(root)
        pip.assert_called_once()
        self.assertTrue((root / ".raven/tui-3.0.52/prompt_toolkit/__init__.py").is_file())


    def test_search_dependency_install_is_local_verified_and_idempotent(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def make_fake_pip(version: str = search_config._SEARCH_VERSION, *, omit: str | None = None):
            def fake_pip(command, **kwargs):
                target = Path(command[command.index("--target") + 1])
                for package in ("ddgs", "click", "lxml", "primp"):
                    if package == omit:
                        continue
                    (target / package).mkdir(exist_ok=True)
                    (target / package / "__init__.py").write_text("", encoding="utf-8")
                dist_info = target / f"ddgs-{version}.dist-info"
                dist_info.mkdir(exist_ok=True)
                (dist_info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: ddgs\nVersion: {version}\n", encoding="utf-8")
                self.assertIn(f"ddgs=={search_config._SEARCH_VERSION}", command)
                self.assertIn("--only-binary=:all:", command)
                self.assertIn("https://pypi.org/simple", command)
                self.assertTrue(kwargs["check"])
            return fake_pip

        with patch("raven.setup.dependencies.subprocess.run", side_effect=make_fake_pip()) as pip, redirect_stderr(io.StringIO()):
            dependencies._install_search(root)
            dependencies._install_search(root)
        pip.assert_called_once()
        target_dir = root / search_config._SEARCH_DIR
        self.assertTrue((target_dir / "ddgs/__init__.py").is_file())
        self.assertTrue((target_dir / ".installed.json").is_file())

        # Force reinstalls even when already valid.
        with patch("raven.setup.dependencies.subprocess.run", side_effect=make_fake_pip()) as pip, redirect_stderr(io.StringIO()):
            dependencies._install_search(root, force=True)
        pip.assert_called_once()

        # Incomplete installation (missing stamp or package) is repaired automatically.
        (target_dir / ".installed.json").unlink()
        with patch("raven.setup.dependencies.subprocess.run", side_effect=make_fake_pip()) as pip, redirect_stderr(io.StringIO()):
            dependencies._install_search(root)
        pip.assert_called_once()

        # Wrong installed version in staged install fails closed and preserves existing valid install.
        with (
            patch("raven.setup.dependencies.subprocess.run", side_effect=make_fake_pip(version="1.0.0")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "version mismatch"),
        ):
            dependencies._install_search(root, force=True)
        self.assertTrue(dependencies._search_installed(target_dir))

        # Incomplete staged install (missing transitive package) fails closed.
        with (
            patch("raven.setup.dependencies.subprocess.run", side_effect=make_fake_pip(omit="primp")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "incomplete"),
        ):
            dependencies._install_search(root, force=True)
        self.assertTrue(dependencies._search_installed(target_dir))


    def test_incomplete_oversized_and_cli_error_handling(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        payload = b"0123456789abcdef"
        sha = hashlib.sha256(payload).hexdigest()

        # Incomplete stream keeps .part intact so re-running can resume.
        inc_dest = root / "models/incomplete.gguf"
        with (
            patch.object(download._OPENER, "open", return_value=_FakeResponse(payload[:6], headers={})),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "Incomplete download"),
        ):
            download._download("https://example.invalid/inc.gguf", inc_dest, sha, len(payload))
        self.assertFalse(inc_dest.exists())
        self.assertEqual(inc_dest.with_name(inc_dest.name + ".part").read_bytes(), payload[:6])

        # Oversized stream exceeding expected_size deletes .part and fails.
        big_dest = root / "models/oversized.gguf"
        with (
            patch.object(download._OPENER, "open", return_value=_FakeResponse(payload + b"EXTRA", headers={})),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "exceeded expected size"),
        ):
            download._download("https://example.invalid/big.gguf", big_dest, sha, len(payload))
        self.assertFalse(big_dest.exists())
        self.assertFalse(big_dest.with_name(big_dest.name + ".part").exists())

        # OSError during install is caught cleanly by main() with exit code 1.
        with (
            patch.object(installer, "install", side_effect=OSError("disk full")),
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(install.main([]), 1)
        self.assertIn("install error: disk full", err.getvalue())

        # install.py --run delegates to run.main([]).
        with (
            patch.object(installer, "install", return_value=(root / "bin/llama/llama-server", root / "models/m.gguf")),
            patch("raven.setup.installer._install_tui") as install_tui,
            patch("raven.setup.installer._install_search") as install_search,
            patch("raven.setup.installer.prepare_advisor") as install_advisor,
            patch("raven.app.main", return_value=0) as run_main,
        ):
            self.assertEqual(install.main(["--run"]), 0)
        run_main.assert_called_once_with([])
        install_tui.assert_called_once_with()
        install_search.assert_called_once_with(force=False)

        # Python < 3.12 rejected clearly.
        with patch.object(installer.sys, "version_info", (3, 11, 9)), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(install.main([]), 1)
        self.assertIn("Python 3.12", err.getvalue())


if __name__ == "__main__":
    unittest.main()
