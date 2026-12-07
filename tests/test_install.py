from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import install
import run


class _FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, *, status: int = 200):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
        return False


def _make_tar_gz(entries: dict[str, bytes], symlinks: dict[str, str] | None = None) -> bytes:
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
    return buf.getvalue()


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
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

    def test_install_downloads_verifies_extracts_and_skips_when_already_installed(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz(
            {
                "llama-b13041/llama-server": b"#!/bin/sh\necho ok\n",
                "llama-b13041/libggml.1.dylib": b"lib",
            },
            symlinks={"llama-b13041/libggml.dylib": "libggml.1.dylib"},
        )
        model_bytes = b"GGUF" + b"\x00" * 64
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        model_sha = hashlib.sha256(model_bytes).hexdigest()

        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{install.LLAMA_BASE_URL}/{asset_name}"
        blobs = {asset_url: tar_bytes, install.MODEL_URL: model_bytes}
        calls = []

        def fake_open(request):
            calls.append((request.full_url, request.get_header("Range")))
            return _FakeResponse(blobs[request.full_url])

        with (
            patch.dict(install.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(install, "MODEL_SHA256", model_sha),
            patch.object(install, "MODEL_SIZE", len(model_bytes)),
            patch.object(install, "_urlopen", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = install.install(root, system="Darwin", machine="arm64")
            self.assertTrue(exe.is_file())
            self.assertTrue((root / "bin/llama/libggml.dylib").is_symlink())
            self.assertEqual(model.read_bytes(), model_bytes)
            self.assertEqual(len(calls), 2)

            # Second run is a no-op once both artifacts are verified
            install.install(root, system="Darwin", machine="arm64")
            self.assertEqual(len(calls), 2)

    def test_install_skips_model_download_when_existing_gguf_present(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        tar_bytes = _make_tar_gz({"llama-b13041/llama-server": b"#!/bin/sh\necho ok\n"})
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        asset_name = "llama-test-macos-arm64.tar.gz"
        asset_url = f"{install.LLAMA_BASE_URL}/{asset_name}"

        custom_model = root / "models" / "Qwen3.5-4B-custom.gguf"
        custom_model.parent.mkdir(parents=True)
        custom_model.write_bytes(b"GGUF-existing-model")

        calls = []

        def fake_open(request):
            calls.append(request.full_url)
            return _FakeResponse(tar_bytes)

        with (
            patch.dict(install.LLAMA_ASSETS, {("darwin", "arm64"): (asset_name, tar_sha, len(tar_bytes))}),
            patch.object(install, "_urlopen", side_effect=fake_open),
            redirect_stderr(io.StringIO()),
        ):
            _, model = install.install(root, system="Darwin", machine="arm64")

        self.assertEqual(model, custom_model)
        self.assertEqual(calls, [asset_url])

    def test_install_extracts_flat_windows_zip_archive(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        zip_bytes = _make_zip({"llama-server.exe": b"MZ-fake", "ggml.dll": b"dll-bytes"})
        model_bytes = b"GGUF-win"
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        model_sha = hashlib.sha256(model_bytes).hexdigest()
        asset_name = "llama-test-win-cpu-x64.zip"
        blobs = {f"{install.LLAMA_BASE_URL}/{asset_name}": zip_bytes, install.MODEL_URL: model_bytes}

        with (
            patch.dict(install.LLAMA_ASSETS, {("windows", "x86_64"): (asset_name, zip_sha, len(zip_bytes))}),
            patch.object(install, "MODEL_SHA256", model_sha),
            patch.object(install, "MODEL_SIZE", len(model_bytes)),
            patch.object(install, "_urlopen", side_effect=lambda req: _FakeResponse(blobs[req.full_url])),
            redirect_stderr(io.StringIO()),
        ):
            exe, model = install.install(root, system="Windows", machine="AMD64")
        self.assertEqual(exe, root / "bin/llama/llama-server.exe")
        self.assertEqual(exe.read_bytes(), b"MZ-fake")
        self.assertEqual((root / "bin/llama/ggml.dll").read_bytes(), b"dll-bytes")
        self.assertEqual(model.read_bytes(), model_bytes)

    def test_download_resumes_partial_file_and_rejects_bad_checksum_or_http(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        payload = b"0123456789abcdef"
        sha = hashlib.sha256(payload).hexdigest()
        dest = root / "models/model.gguf"
        dest.parent.mkdir(parents=True)
        dest.with_name(dest.name + ".part").write_bytes(payload[:6])

        observed_ranges = []

        def resume_open(request):
            rng = request.get_header("Range")
            observed_ranges.append(rng)
            self.assertEqual(rng, "bytes=6-")
            return _FakeResponse(payload[6:], status=206)

        with patch.object(install, "_urlopen", side_effect=resume_open), redirect_stderr(io.StringIO()):
            install._download("https://example.invalid/model.gguf", dest, sha, len(payload))
        self.assertEqual(observed_ranges, ["bytes=6-"])
        self.assertEqual(dest.read_bytes(), payload)

        bad_dest = root / "models/bad.gguf"
        with (
            patch.object(install, "_urlopen", return_value=_FakeResponse(b"corrupted")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"),
        ):
            install._download("https://example.invalid/bad.gguf", bad_dest, sha, 9)
        self.assertFalse(bad_dest.exists())
        self.assertFalse(bad_dest.with_name(bad_dest.name + ".part").exists())

        with self.assertRaisesRegex(RuntimeError, "non-HTTPS"):
            install._download("http://example.invalid/model.gguf", bad_dest, sha)

    def test_safe_extract_rejects_path_traversal_in_zip_and_tar(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        bad_zip = root / "bad.zip"
        bad_zip.write_bytes(_make_zip({"../escape.txt": b"nope"}))
        with self.assertRaisesRegex(RuntimeError, "unsafe zip entry"):
            install._safe_extract_zip(bad_zip, root / "out_zip")

        bad_tar = root / "bad.tar.gz"
        bad_tar.write_bytes(_make_tar_gz({"../escape.txt": b"nope"}))
        with self.assertRaises(Exception):
            install._safe_extract_tar(bad_tar, root / "out_tar")
        self.assertFalse((root / "escape.txt").exists())

    def test_run_entrypoint_delegates_to_raven_main(self):
        with patch("raven.__main__.main", return_value=0) as main_mock:
            self.assertEqual(run.main(["Hello"]), 0)
        main_mock.assert_called_once_with(["Hello"])


if __name__ == "__main__":
    unittest.main()
