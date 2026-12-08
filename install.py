#!/usr/bin/env python3
"""Download and verify llama-server (for this OS) and the default GGUF model."""

import argparse
from contextlib import suppress
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import run
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR
from raven.tools.config import _SEARCH_VERSION, _SEARCH_DIR
from raven.models.registry import inspect_models, validate_gguf
from raven.paths import local_path, workspace_lock

_ROOT = Path(__file__).resolve().parent
_CHUNK_BYTES = 1_048_576
_USER_AGENT = "raven-install/1.0"

LLAMA_TAG = "b13041"
LLAMA_BASE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}"
LLAMA_ASSETS: dict[tuple[str, str], tuple[str, str, int]] = {
    ("darwin", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-macos-arm64.tar.gz",
        "83ffec2854024e57601771881029bc06d730ae6f2b3de6b990ada24823472c64",
        17_195_556,
    ),
    ("darwin", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-macos-x64.tar.gz",
        "f9af8801395ae03c74682f5046142d4e82c08f5586c0478ac40d7a8e2276bbc4",
        12_803_107,
    ),
    ("linux", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-ubuntu-x64.tar.gz",
        "dd5996d2b31493e9de650e9751aaaed3d4fc019b7c92073f9c3024b7cf61ed9a",
        23_819_012,
    ),
    ("linux", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-ubuntu-arm64.tar.gz",
        "3ffe6acc7078816c6297aeb56a7469f3df6389a552d1572e634bfd4a28915a17",
        19_359_041,
    ),
    ("windows", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-win-cpu-x64.zip",
        "014e9f29c16027b371c8bb6e73feb77b55a34db41a809ed0feba23d9c8699282",
        25_631_494,
    ),
    ("windows", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-win-cpu-arm64.zip",
        "11fc88dcd75c5e7d720b2bdf80dc698df711796bdd544177a9d8f1a6058982de",
        13_560_673,
    ),
}

MODEL_REPO = "ggml-org/Qwen3.5-4B-GGUF"
MODEL_REVISION = "8d43d974efc48399cb58957ad49c8b26bf5a109c"
MODEL_FILE = "Qwen3.5-4B-Q4_K_M.gguf"
MODEL_URL = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_FILE}"
MODEL_SHA256 = "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"
MODEL_SIZE = 3_032_091_584


class _HTTPSOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject non-HTTPS redirects before opening the redirected connection."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme.lower() != "https":
            with suppress(Exception):
                fp.close()
            raise RuntimeError(f"Refusing redirect to non-HTTPS URL: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HTTPSOnlyRedirectHandler)


def _normalize_platform(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    sys_name = (system or platform.system()).strip().lower()
    arch_raw = (machine or platform.machine()).strip().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64"}.get(arch_raw, arch_raw)
    return sys_name, arch


def platform_asset(system: str | None = None, machine: str | None = None) -> tuple[str, str, int, str]:
    key = _normalize_platform(system, machine)
    if key not in LLAMA_ASSETS:
        supported = ", ".join(f"{os_name}/{cpu}" for os_name, cpu in sorted(LLAMA_ASSETS))
        raise RuntimeError(f"Unsupported platform {key[0]}/{key[1]} (supported: {supported})")
    asset_name, sha256, size = LLAMA_ASSETS[key]
    return asset_name, sha256, size, ("llama-server.exe" if key[0] == "windows" else "llama-server")


def _sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _format_bytes(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if count < 1024 or unit == "GiB":
            return f"{count:.1f} {unit}" if unit != "B" else f"{int(count)} B"
        count /= 1024
    return f"{count:.1f} GiB"


def _download(url: str, destination: Path, expected_sha256: str, expected_size: int | None = None,
              *, label: str = "", force: bool = False) -> Path:
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise RuntimeError(f"Refusing non-HTTPS download URL: {url}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    name = label or destination.name
    if force:
        part.unlink(missing_ok=True)

    offset = part.stat().st_size if part.is_file() else 0
    if expected_size is not None and offset == expected_size:
        if _sha256_file(part) == expected_sha256:
            os.replace(part, destination)
            return destination
        part.unlink()
        offset = 0
    elif expected_size is not None and offset > expected_size:
        part.unlink()
        offset = 0

    for attempt in range(2):
        headers = {"User-Agent": _USER_AGENT}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
        try:
            response = _OPENER.open(urllib.request.Request(url, headers=headers), timeout=60)
        except urllib.error.HTTPError as error:
            if error.code == 416 and offset > 0 and attempt == 0:
                part.unlink(missing_ok=True)
                offset = 0
                continue
            raise RuntimeError(f"Download failed for {name}: HTTP {error.code}") from error
        except OSError as error:
            raise RuntimeError(f"Download failed for {name}: {error}") from error

        with response:
            final_url = response.geturl() if hasattr(response, "geturl") else url
            if final_url and urllib.parse.urlsplit(final_url).scheme.lower() != "https":
                raise RuntimeError(f"Refusing non-HTTPS download destination: {final_url}")

            status = getattr(response, "status", 200)
            if status not in (200, 206) or (status == 206 and offset == 0):
                raise RuntimeError(f"Unexpected HTTP {status} downloading {name}")

            resuming = offset > 0 and status == 206
            resp_headers = getattr(response, "headers", None)
            if resuming:
                content_range = resp_headers.get("Content-Range") if resp_headers is not None else None
                if not content_range or not content_range.strip().startswith(f"bytes {offset}-"):
                    raise RuntimeError(f"Invalid resume Content-Range for {name}: {content_range}")
            else:
                offset = 0

            length = resp_headers.get("Content-Length") if resp_headers is not None else None
            total = (offset + int(length.strip())) if (length and length.strip().isdigit()) else expected_size
            written, tty, last_report = offset, sys.stderr.isatty(), 0.0
            note = f"Resuming {name} at {_format_bytes(offset)}..." if resuming else (
                f"Downloading {name} ({_format_bytes(total)})..." if total else f"Downloading {name}..."
            )
            print(note, file=sys.stderr, flush=True)
            with part.open("ab" if resuming else "wb") as out:
                while chunk := response.read(_CHUNK_BYTES):
                    written += len(chunk)
                    if expected_size is not None and written > expected_size:
                        out.close()
                        part.unlink(missing_ok=True)
                        raise RuntimeError(f"Download exceeded expected size for {name}")
                    out.write(chunk)
                    now = time.monotonic()
                    if tty and (now - last_report >= 0.25 or (total and written >= total)):
                        pct = f" ({written * 100 / total:5.1f}%)" if total else ""
                        print(f"\r  {_format_bytes(written)}{pct}", end="", file=sys.stderr, flush=True)
                        last_report = now
            if tty:
                print(file=sys.stderr, flush=True)
            if expected_size is not None and written < expected_size:
                raise RuntimeError(
                    f"Incomplete download for {name} ({written}/{expected_size} bytes). Re-run install.py to resume."
                )
        break

    print(f"Verifying SHA-256 for {name}...", file=sys.stderr, flush=True)
    actual = _sha256_file(part)
    if actual != expected_sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {name}: expected {expected_sha256}, got {actual}")
    os.replace(part, destination)
    return destination


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    try:
        with tarfile.open(archive, "r:*") as tf:
            tf.extractall(dest.resolve(), filter="data")
    except (tarfile.TarError, OSError) as error:
        raise RuntimeError(f"Refusing unsafe or invalid tar archive ({archive.name}): {error}") from error


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    root = dest.resolve()
    try:
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                if stat.S_ISLNK((info.external_attr >> 16) & 0o170000):
                    raise RuntimeError(f"Refusing symlink inside zip archive: {info.filename}")
                rel = PurePosixPath(info.filename.replace("\\", "/"))
                if rel.is_absolute() or ".." in rel.parts or (rel.parts and ":" in rel.parts[0]):
                    raise RuntimeError(f"Refusing unsafe zip entry: {info.filename}")
                target = (root / Path(*rel.parts)).resolve()
                if not target.is_relative_to(root):
                    raise RuntimeError(f"Refusing escaping zip entry: {info.filename}")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK_BYTES)
    except (zipfile.BadZipFile, OSError) as error:
        raise RuntimeError(f"Refusing unsafe or invalid zip archive ({archive.name}): {error}") from error


def _extract_llama(archive: Path, target_dir: Path, exe_name: str, stamp: dict) -> Path:
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target_dir.parent, prefix=".llama-extract-") as tmp:
        stage = Path(tmp) / "content"
        stage.mkdir()
        (_safe_extract_zip if archive.name.endswith(".zip") else _safe_extract_tar)(archive, stage)

        matches = [path for path in stage.rglob(exe_name) if path.is_file()]
        if not matches:
            raise RuntimeError(f"Archive {archive.name} did not contain {exe_name}")
        source_dir = matches[0].parent
        if os.name != "nt":
            matches[0].chmod(matches[0].stat().st_mode | 0o755)
        (source_dir / ".installed.json").write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")

        backup = target_dir.parent / f".{target_dir.name}.old-{os.getpid()}"
        if backup.exists():
            shutil.rmtree(backup)
        moved_old = False
        try:
            if target_dir.exists():
                target_dir.rename(backup)
                moved_old = True
            shutil.move(str(source_dir), str(target_dir))
        except BaseException:
            if moved_old and backup.exists() and not target_dir.exists():
                with suppress(OSError):
                    backup.rename(target_dir)
            raise
        if moved_old and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    return target_dir / exe_name


def _llama_installed(llama_dir: Path, exe_name: str, expected_stamp: dict) -> bool:
    stamp_path = llama_dir / ".installed.json"
    if not (llama_dir / exe_name).is_file() or not stamp_path.is_file():
        return False
    try:
        return json.loads(stamp_path.read_text(encoding="utf-8")) == expected_stamp
    except (OSError, ValueError):
        return False


def install(root: Path = _ROOT, *, dry_run: bool = False, force: bool = False,
            system: str | None = None, machine: str | None = None) -> tuple[Path, Path]:
    asset_name, asset_sha, asset_size, exe_name = platform_asset(system, machine)
    asset_url = f"{LLAMA_BASE_URL}/{asset_name}"
    llama_dir = local_path(Path("bin/llama"), root)
    exe_path = llama_dir / exe_name
    model_path = local_path(Path("models") / MODEL_FILE, root)
    stamp = {"tag": LLAMA_TAG, "asset": asset_name, "sha256": asset_sha}

    if dry_run:
        os_name, arch = _normalize_platform(system, machine)
        print(
            f"Platform:     {os_name}/{arch}\n"
            f"llama-server: {asset_url}\n"
            f"  sha256:     {asset_sha} ({_format_bytes(asset_size)})\n"
            f"  target:     {exe_path}\n"
            f"Model:        {MODEL_URL}\n"
            f"  sha256:     {MODEL_SHA256} ({_format_bytes(MODEL_SIZE)})\n"
            f"  target:     {model_path}\n"
            f"Terminal UI:  prompt_toolkit=={_TUI_VERSION}\n"
            f"  target:     {local_path(_TUI_DIR, root)}\n"
            f"Web search:   ddgs=={_SEARCH_VERSION}\n"
            f"  target:     {local_path(_SEARCH_DIR, root)}"
        )
        return exe_path, model_path

    busy = "Raven is currently running or installing in this workspace. Stop it before running install.py."
    with workspace_lock(root, busy_message=busy):
        if not force and _llama_installed(llama_dir, exe_name, stamp):
            print(f"Already installed: {exe_path} ({LLAMA_TAG})", file=sys.stderr, flush=True)
        else:
            archive_path = local_path(Path("bin") / asset_name, root)
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                _download(asset_url, archive_path, asset_sha, asset_size, label=asset_name, force=force)
                _extract_llama(archive_path, llama_dir, exe_name, stamp)
            finally:
                archive_path.unlink(missing_ok=True)
            print(f"Installed llama-server: {exe_path}", file=sys.stderr, flush=True)

        existing = inspect_models(root)
        if existing is None:
            _download(MODEL_URL, model_path, MODEL_SHA256, MODEL_SIZE, label=MODEL_FILE, force=force)
            print(f"Installed model: {model_path}", file=sys.stderr, flush=True)
        elif existing.name == MODEL_FILE:
            if force:
                _download(MODEL_URL, model_path, MODEL_SHA256, MODEL_SIZE, label=MODEL_FILE, force=True)
                print(f"Reinstalled model: {model_path}", file=sys.stderr, flush=True)
            else:
                print(f"Verifying existing model: {existing}...", file=sys.stderr, flush=True)
                try:
                    validate_gguf(existing)
                    verified = existing.stat().st_size == MODEL_SIZE and _sha256_file(existing) == MODEL_SHA256
                except (RuntimeError, OSError):
                    verified = False
                if not verified:
                    hint = "python install.py" if os.name == "nt" else "python3 install.py"
                    raise RuntimeError(
                        f"Existing default model failed integrity check ({existing}). "
                        f"Run `{hint} --force` to re-download it."
                    )
                model_path = existing
                print(f"Already installed and verified: {model_path}", file=sys.stderr, flush=True)
        else:
            validate_gguf(existing)
            model_path = existing
            print(f"Using existing custom model: {model_path}", file=sys.stderr, flush=True)

    return exe_path, model_path


def _dist_version(target: Path, package_name: str) -> str | None:
    if not target.is_dir():
        return None
    wanted = package_name.lower().replace("-", "_")
    for dist in importlib.metadata.distributions(path=[str(target)]):
        name = (dist.metadata.get("Name") or "").lower().replace("-", "_")
        if name == wanted:
            return dist.version
    return None


def _search_stamp() -> dict[str, str]:
    return {
        "ddgs": _SEARCH_VERSION,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }


def _search_installed(target: Path) -> bool:
    if not all((target / pkg / "__init__.py").is_file() for pkg in ("ddgs", "click", "lxml", "primp")):
        return False
    if _dist_version(target, "ddgs") != _SEARCH_VERSION:
        return False
    stamp_path = target / ".installed.json"
    if not stamp_path.is_file():
        return False
    try:
        return json.loads(stamp_path.read_text(encoding="utf-8")) == _search_stamp()
    except (OSError, ValueError):
        return False


def _replace_directory(source: Path, target: Path) -> None:
    backup = target.parent / f".{target.name}.old-{os.getpid()}"
    if backup.exists():
        shutil.rmtree(backup)
    moved_old = False
    try:
        if target.exists():
            target.rename(backup)
            moved_old = True
        shutil.move(str(source), str(target))
    except BaseException:
        if moved_old and backup.exists() and not target.exists():
            with suppress(OSError):
                backup.rename(target)
        raise
    if moved_old and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def _install_tui(root: Path = _ROOT) -> None:
    with workspace_lock(root):
        target = local_path(_TUI_DIR, root)
        if all((target / package / "__init__.py").is_file() for package in ("prompt_toolkit", "wcwidth")):
            return
        with tempfile.TemporaryDirectory(dir=target.parent, prefix="tui-") as staging:
            stage = Path(staging) / "pkg"
            stage.mkdir()
            print("Installing Raven terminal UI...", file=sys.stderr, flush=True)
            try:
                subprocess.run([
                    sys.executable, "-m", "pip", "--isolated", "install", "--no-input",
                    "--disable-pip-version-check", "--only-binary=:all:",
                    "--index-url", "https://pypi.org/simple", "--target", str(stage),
                    f"prompt_toolkit=={_TUI_VERSION}",
                ], check=True, timeout=120)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                raise RuntimeError("Could not install terminal UI. Ensure Python pip is available and retry install.py.") from error
            if not all((stage / package / "__init__.py").is_file() for package in ("prompt_toolkit", "wcwidth")):
                raise RuntimeError("Terminal UI installation is incomplete")
            _replace_directory(stage, target)


def _install_search(root: Path = _ROOT, *, force: bool = False) -> None:
    with workspace_lock(root):
        target = local_path(_SEARCH_DIR, root)
        if not force and _search_installed(target):
            return
        with tempfile.TemporaryDirectory(dir=target.parent, prefix="search-") as staging:
            stage = Path(staging) / "pkg"
            stage.mkdir()
            print(f"Installing Raven web search (ddgs {_SEARCH_VERSION})...", file=sys.stderr, flush=True)
            try:
                subprocess.run([
                    sys.executable, "-m", "pip", "--isolated", "install", "--no-input",
                    "--disable-pip-version-check", "--only-binary=:all:",
                    "--index-url", "https://pypi.org/simple", "--target", str(stage),
                    f"ddgs=={_SEARCH_VERSION}",
                ], check=True, timeout=180)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(
                    "Could not install web search dependency (ddgs). "
                    "Ensure Python pip is available and retry install.py."
                ) from error
            if not all((stage / pkg / "__init__.py").is_file() for pkg in ("ddgs", "click", "lxml", "primp")):
                raise RuntimeError("Web search installation is incomplete")
            installed_ver = _dist_version(stage, "ddgs")
            if installed_ver != _SEARCH_VERSION:
                raise RuntimeError(
                    f"Web search version mismatch: expected {_SEARCH_VERSION}, got {installed_ver or 'unknown'}"
                )
            (stage / ".installed.json").write_text(json.dumps(_search_stamp(), indent=2) + "\n", encoding="utf-8")
            _replace_directory(stage, target)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("install error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Download and verify llama-server and Qwen3.5-4B GGUF for Raven.",
    )
    parser.add_argument("--dry-run", action="store_true", help="show resolved downloads without writing files")
    parser.add_argument("--force", action="store_true", help="re-download and reinstall verified default assets")
    parser.add_argument("--run", action="store_true", help="start Raven immediately after installation")
    args = parser.parse_args(argv)
    try:
        install(dry_run=args.dry_run, force=args.force)
        if not args.dry_run:
            _install_tui()
            _install_search(force=args.force)
    except (RuntimeError, OSError) as error:
        print(f"install error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInstallation cancelled.", file=sys.stderr)
        return 130
    if args.dry_run:
        return 0
    if args.run:
        return run.main([])
    print(f"Setup complete. Start Raven with: {'python run.py' if os.name == 'nt' else 'python3 run.py'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
