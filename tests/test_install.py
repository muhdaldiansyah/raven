from contextlib import redirect_stderr, redirect_stdout
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import os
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
                name, sha, size, resolved_exe = install.platform_asset(system, machine)
                self.assertTrue(name.endswith(suffix))
                self.assertEqual(len(sha), 64)
                self.assertGreater(size, 0)
                self.assertEqual(resolved_exe, exe)
        with self.assertRaisesRegex(RuntimeError, "Unsupported platform"):
            install.platform_asset("FreeBSD", "x86_64")

    def test_dry_run_prints_plan_without_writing_files(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with redirect_stdout(io.StringIO()) as out:
            exe, model = install.install(root, dry_run=True, system="Linux", machine="x86_64")
        self.assertEqual(exe, root / "bin/llama/llama-server")
        self.assertEqual(model, root / "models" / install.MODEL_FILE)
        self.assertIn("bin-ubuntu-x64.tar.gz", out.getvalue())
        self.assertIn(install.MODEL_SHA256, out.getvalue())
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
        asset_url = f"{install.LLAMA_BASE_URL}/{asset_name}"
        blobs = {asset_url: tar_bytes, install.MODEL_URL: model_bytes}
        calls = []

        def fake_open(request, timeout=60):
            calls.append((request.full_url, request.get_header("Range")))
            return _FakeResponse(blobs[request.full_url], url=request.full_url)

        with (
            patch.dict(install.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(install, "MODEL_SHA256", model_sha),
            patch.object(install, "MODEL_SIZE", len(model_bytes)),
            patch.object(install._OPENER, "open", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = install.install(root, system="Darwin", machine="arm64")
            self.assertTrue(exe.is_file())
            self.assertTrue((root / "bin/llama/libggml.dylib").is_symlink())
            self.assertEqual(model.read_bytes(), model_bytes)
            self.assertEqual(len(calls), 2)

            # Second run verifies existing default model size & SHA-256 without re-downloading.
            install.install(root, system="Darwin", machine="arm64")
            self.assertEqual(len(calls), 2)

    def test_existing_default_model_fails_on_corruption_and_repairs_with_force(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz({"llama-b13041/llama-server": b"#!/bin/sh\necho ok\n"})
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{install.LLAMA_BASE_URL}/{asset_name}"

        good_model = _fake_gguf(b"good-weights")
        good_sha = hashlib.sha256(good_model).hexdigest()
        bad_model = _fake_gguf(b"corrupted!!")

        default_path = root / "models" / install.MODEL_FILE
        default_path.parent.mkdir(parents=True)
        default_path.write_bytes(bad_model)

        blobs = {asset_url: tar_bytes, install.MODEL_URL: good_model}

        with (
            patch.dict(install.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(install, "MODEL_SHA256", good_sha),
            patch.object(install, "MODEL_SIZE", len(good_model)),
            patch.object(install._OPENER, "open", side_effect=lambda req, timeout=60: _FakeResponse(blobs[req.full_url], url=req.full_url)),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(RuntimeError, "failed integrity check"):
                install.install(root, system="Darwin", machine="arm64")
            # Corrupted file is not silently deleted without --force.
            self.assertEqual(default_path.read_bytes(), bad_model)

            _, repaired = install.install(root, force=True, system="Darwin", machine="arm64")
            self.assertEqual(repaired, default_path)
            self.assertEqual(repaired.read_bytes(), good_model)

    def test_custom_gguf_accepted_preserved_on_force_and_invalid_or_multiple_rejected(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        outside = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz({"llama-b13041/llama-server": b"#!/bin/sh\necho ok\n"})
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{install.LLAMA_BASE_URL}/{asset_name}"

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
            patch.dict(install.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(install._OPENER, "open", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            _, model = install.install(root, system="Darwin", machine="arm64")
            self.assertEqual(model, custom)
            self.assertEqual(calls, [asset_url])

            # --force reinstalls runtime but preserves custom GGUF untouched without downloading a second model.
            _, model_forced = install.install(root, force=True, system="Darwin", machine="arm64")
            self.assertEqual(model_forced, custom)
            self.assertEqual(custom.read_bytes(), custom_bytes)
            self.assertEqual(calls, [asset_url, asset_url])

            # Multiple GGUF files fail clearly without downloading anything.
            extra = models_dir / "second.gguf"
            extra.write_bytes(_fake_gguf(b"second"))
            with self.assertRaisesRegex(RuntimeError, "Multiple GGUF files"):
                install.install(root, system="Darwin", machine="arm64")
            extra.unlink()

            # Invalid GGUF header fails clearly without deleting the user's file.
            custom.write_bytes(b"NOT_A_GGUF_FILE")
            with self.assertRaisesRegex(RuntimeError, "Invalid or corrupted GGUF"):
                install.install(root, system="Darwin", machine="arm64")
            self.assertEqual(custom.read_bytes(), b"NOT_A_GGUF_FILE")
            custom.unlink()

            # Escaping symlink is rejected.
            escaped = outside / "outside.gguf"
            escaped.write_bytes(_fake_gguf(b"escaped"))
            (models_dir / "link.gguf").symlink_to(escaped)
            with self.assertRaisesRegex(RuntimeError, "outside Raven"):
                install.install(root, system="Darwin", machine="arm64")

    def test_install_extracts_flat_windows_zip_archive(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        zip_bytes = _make_zip({"llama-server.exe": b"MZ-fake", "ggml.dll": b"dll-bytes"})
        model_bytes = _fake_gguf(b"win")
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        model_sha = hashlib.sha256(model_bytes).hexdigest()
        asset_name = "llama-test-win-cpu-x64.zip"
        blobs = {f"{install.LLAMA_BASE_URL}/{asset_name}": zip_bytes, install.MODEL_URL: model_bytes}

        with (
            patch.dict(install.LLAMA_ASSETS, {("windows", "x86_64"): (asset_name, zip_sha, len(zip_bytes))}),
            patch.object(install, "MODEL_SHA256", model_sha),
            patch.object(install, "MODEL_SIZE", len(model_bytes)),
            patch.object(install._OPENER, "open", side_effect=lambda req, timeout=60: _FakeResponse(blobs[req.full_url], url=req.full_url)),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = install.install(root, system="Windows", machine="AMD64")
        self.assertEqual(exe, root / "bin/llama/llama-server.exe")
        self.assertEqual(exe.read_bytes(), b"MZ-fake")
        self.assertEqual((root / "bin/llama/ggml.dll").read_bytes(), b"dll-bytes")
        self.assertEqual(model.read_bytes(), model_bytes)

    def test_download_resume_validation_content_length_checksum_and_https(self):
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

        with patch.object(install._OPENER, "open", side_effect=resume_open), redirect_stderr(io.StringIO()):
            install._download("https://example.invalid/model.gguf", dest, sha, len(payload))
        self.assertEqual(observed_ranges, ["bytes=6-"])
        self.assertEqual(dest.read_bytes(), payload)

        # Mismatched Content-Range on resume fails closed.
        bad_resume = root / "models/bad_resume.gguf"
        bad_resume.with_name(bad_resume.name + ".part").write_bytes(payload[:6])
        with (
            patch.object(
                install._OPENER,
                "open",
                return_value=_FakeResponse(
                    payload[6:], status=206,
                    headers={"Content-Length": str(len(payload) - 6), "Content-Range": "bytes 0-15/16"},
                ),
            ),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "Mismatched resume range"),
        ):
            install._download("https://example.invalid/bad_resume.gguf", bad_resume, sha, len(payload))

        # Unexpected Content-Length fails before writing.
        bad_len = root / "models/bad_len.gguf"
        with (
            patch.object(
                install._OPENER,
                "open",
                return_value=_FakeResponse(payload, headers={"Content-Length": "999"}),
            ),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "Unexpected Content-Length"),
        ):
            install._download("https://example.invalid/bad_len.gguf", bad_len, sha, len(payload))

        # Bad checksum removes .part and destination.
        bad_dest = root / "models/bad.gguf"
        with (
            patch.object(install._OPENER, "open", return_value=_FakeResponse(b"corrupted")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"),
        ):
            install._download("https://example.invalid/bad.gguf", bad_dest, sha, 9)
        self.assertFalse(bad_dest.exists())
        self.assertFalse(bad_dest.with_name(bad_dest.name + ".part").exists())

        # Non-HTTPS URL rejected before connecting.
        with self.assertRaisesRegex(RuntimeError, "non-HTTPS"):
            install._download("http://example.invalid/model.gguf", bad_dest, sha)

    def test_insecure_https_redirect_is_rejected_before_contacting_http_target(self):
        hits = []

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

                from email.message import Message

                class FakeHTTPSRedirect(urllib.request.HTTPSHandler):
                    def https_open(self, req):
                        headers = Message()
                        headers["Location"] = insecure_target
                        resp = urllib.response.addinfourl(
                            io.BytesIO(b""),
                            headers,
                            req.full_url,
                            code=302,
                        )
                        resp.msg = "Found"
                        return resp

                opener = urllib.request.build_opener(FakeHTTPSRedirect, install._HTTPSOnlyRedirectHandler)
                root = Path(self.enterContext(TemporaryDirectory())).resolve()
                with (
                    patch.object(install, "_OPENER", opener),
                    redirect_stderr(io.StringIO()),
                    self.assertRaisesRegex(RuntimeError, "Refusing redirect to non-HTTPS"),
                ):
                    install._download("https://example.invalid/start", root / "out.bin", "0" * 64, 10)
            finally:
                trap.shutdown()
                thread.join()

        self.assertEqual(hits, [])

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

        opener = urllib.request.build_opener(FakeHTTPSChain, install._HTTPSOnlyRedirectHandler)
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch.object(install, "_OPENER", opener), redirect_stderr(io.StringIO()):
            out = install._download("https://example.invalid/start", root / "ok.bin", sha, len(payload))
        self.assertEqual(out.read_bytes(), payload)

    def test_safe_extract_rejects_traversal_symlinks_hardlinks_and_preserves_rollback(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        # Zip path traversal, Windows drive escape, and zip symlink are rejected.
        for bad_name, content, symlinks in (
            ("../escape.txt", b"nope", None),
            ("C:escape.txt", b"nope", None),
            ("ok.txt", b"ok", {"link": "../outside"}),
        ):
            bad_zip = root / "bad.zip"
            bad_zip.write_bytes(_make_zip({bad_name: content}, symlinks=symlinks))
            with self.assertRaises(RuntimeError):
                install._safe_extract_zip(bad_zip, root / "out_zip")

        # Tar traversal, escaping symlink, and escaping hardlink are rejected by PEP 706 filter="data".
        for archive_bytes in (
            _make_tar_gz({"../escape.txt": b"nope"}),
            _make_tar_gz({"ok.txt": b"ok"}, symlinks={"bad_sym": "../../etc/passwd"}),
            _make_tar_gz({"ok.txt": b"ok"}, hardlinks={"bad_lnk": "../../etc/passwd"}),
        ):
            bad_tar = root / "bad.tar.gz"
            bad_tar.write_bytes(archive_bytes)
            with self.assertRaises(RuntimeError):
                install._safe_extract_tar(bad_tar, root / "out_tar")
        self.assertFalse((root / "escape.txt").exists())

        # Atomic replacement rolls back existing runtime if move fails.
        llama_dir = root / "bin/llama"
        llama_dir.mkdir(parents=True)
        (llama_dir / "llama-server").write_text("previous-working-runtime")
        good_tar = root / "good.tar.gz"
        good_tar.write_bytes(_make_tar_gz({"llama-b13041/llama-server": b"new-runtime"}))
        with (
            patch.object(install.shutil, "move", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            install._extract_llama(good_tar, llama_dir, "llama-server", {"tag": "test"})
        self.assertEqual((llama_dir / "llama-server").read_text(), "previous-working-runtime")

    def test_concurrent_workspace_lock_blocks_destructive_install(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with install.workspace_lock(root):
            with self.assertRaisesRegex(RuntimeError, "currently running or installing"):
                install.install(root, system="Darwin", machine="arm64")

    def test_incomplete_preserves_part_oversized_deletes_part_and_cli_flags(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        payload = b"0123456789abcdef"
        sha = hashlib.sha256(payload).hexdigest()

        # Incomplete stream keeps .part intact so re-running can resume.
        inc_dest = root / "models/incomplete.gguf"
        with (
            patch.object(install._OPENER, "open", return_value=_FakeResponse(payload[:6], headers={})),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "Incomplete download"),
        ):
            install._download("https://example.invalid/inc.gguf", inc_dest, sha, len(payload))
        self.assertFalse(inc_dest.exists())
        self.assertEqual(inc_dest.with_name(inc_dest.name + ".part").read_bytes(), payload[:6])

        # Oversized stream exceeding expected_size deletes .part and fails.
        big_dest = root / "models/oversized.gguf"
        with (
            patch.object(install._OPENER, "open", return_value=_FakeResponse(payload + b"EXTRA", headers={})),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "exceeded expected size"),
        ):
            install._download("https://example.invalid/big.gguf", big_dest, sha, len(payload))
        self.assertFalse(big_dest.exists())
        self.assertFalse(big_dest.with_name(big_dest.name + ".part").exists())

        # Missing Content-Range on 206 resume fails closed.
        missing_cr = root / "models/no_cr.gguf"
        missing_cr.with_name(missing_cr.name + ".part").write_bytes(payload[:6])
        with (
            patch.object(install._OPENER, "open", return_value=_FakeResponse(payload[6:], status=206, headers={"Content-Length": "10"})),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "Missing Content-Range"),
        ):
            install._download("https://example.invalid/no_cr.gguf", missing_cr, sha, len(payload))

        # install.py --run delegates to run.main([]) after releasing lock.
        with (
            patch.object(install, "install", return_value=(root / "bin/llama/llama-server", root / "models/m.gguf")),
            patch("run.main", return_value=0) as run_main,
        ):
            self.assertEqual(install.main(["--run"]), 0)
        run_main.assert_called_once_with([])

        # Python < 3.12 rejected clearly.
        with patch.object(install.sys, "version_info", (3, 11, 9)), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(install.main([]), 1)
        self.assertIn("Python 3.12", err.getvalue())


if __name__ == "__main__":
    unittest.main()
