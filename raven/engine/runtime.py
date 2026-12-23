"""The pinned llama.cpp runtimes on disk and which one a model starts with.

Every platform has the base runtime in bin/llama/ (b13041). On darwin-arm64 the optimized runtime
in bin/llama-b13368/ serves the verified Default and the M2 Ora profile. Each directory holds its own
libraries (loaded via @loader_path) and its own .installed.json, so the two builds never mix.
"""
from dataclasses import dataclass
import os
from pathlib import Path
from stat import S_ISREG

from raven.paths import _LLAMA_DIR, _OPTIMIZED_DIR, _executable_path, _install_hint, local_path
from raven.setup.archive import _llama_installed
from raven.setup.assets import (LLAMA_TAG, MODEL_FILE, MODEL_SHA256, MODEL_SIZE, OPTIMIZED_TAG,
                                optimized_asset, platform_asset)
from raven.setup.download import _sha256_file


@dataclass(frozen=True)
class Runtime:
    tag: str
    directory: Path  # workspace-relative
    asset: str
    sha256: str

    @property
    def stamp(self) -> dict:
        return {"tag": self.tag, "asset": self.asset, "sha256": self.sha256}


def base(system: str | None = None, machine: str | None = None) -> Runtime:
    asset, sha256, _, _ = platform_asset(system, machine)
    return Runtime(LLAMA_TAG, _LLAMA_DIR, asset, sha256)


def optimized(system: str | None = None, machine: str | None = None) -> Runtime | None:
    pinned = optimized_asset(system, machine)
    return Runtime(OPTIMIZED_TAG, _OPTIMIZED_DIR, pinned[0], pinned[1]) if pinned else None


def installed(runtime: Runtime, root: Path | None = None) -> bool:
    """The install stamp (written only after a verified download) matches this runtime's pin."""
    return _llama_installed(local_path(runtime.directory, root), _executable_path().name, runtime.stamp)


def tag_of(directory: Path, root: Path | None = None) -> str:
    """The tag of the runtime installed in `directory`, or "unverified"."""
    try:
        for runtime in (base(), optimized()):
            if runtime is not None and runtime.directory == directory and installed(runtime, root):
                return runtime.tag
    except (OSError, RuntimeError):
        pass
    return "unverified"


# The server lives in these libraries (llama.cpp b13368 = v1.2.0, ggml v1.3.0,
# llama-b13368-bin-macos-arm64.tar.gz); the launcher only loads them.
OPTIMIZED_LIBS = {
    "libllama-server-impl.dylib": "50d6e823b7ae097e5450af56492e4acd3b1d2d20587f46446c6e16138c1828fe",
    "libllama.1.2.0.dylib": "0c655b4411957e794542ff92b580046b1a4f5b2882341e685faf1cd6f51b8593",
    "libllama-common.1.2.0.dylib": "bd9ecca8fa3424c5647d88268cb61c9bcb4fc08c27a151db32021bd867e404d2",
    "libggml-base.1.3.0.dylib": "fc190dcb463397b2c4625e10d85c11bfe17a62a628101861bb4bf96e2a5ee095",
    "libggml-cpu.1.3.0.dylib": "0259378bd71db757e0bbfdeb77f001c4c223ab7a4d1e9ad452fef159acd31425",
    "libggml-metal.1.3.0.dylib": "e2e64c1d09a40fdfaf1eec0f8dc48204baeb338aff1c53c3de227e9dd6605562",
    "libggml.1.3.0.dylib": "ebac3289a44b9b2cb882515a84145490b7b6457c1a668bdaaae4a5d7621faf3a",
}

_digests: dict[tuple, str] = {}  # Same filename and mtime can survive an atomic replacement.


def _file_key(path: Path, size: int | None):
    stat = path.lstat()
    if S_ISREG(stat.st_mode) and (size is None or stat.st_size == size):
        return (str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def matches(path: Path, sha256: str, size: int | None = None, *, cancel_event=None) -> bool:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    try:
        key = _file_key(path, size)
        if key is None:
            return False
        if key not in _digests:
            digest = _sha256_file(path, cancel_event=cancel_event)
            if _file_key(path, size) != key:
                return False  # changed during verification
            _digests[key] = digest
        return _digests[key] == sha256
    except (OSError, RuntimeError):
        return False


def verified_default(weights: Path | None, *, cancel_event=None) -> bool:
    """Pinned Default identity, independent of platform or runtime installation."""
    return (weights is not None and weights.name == MODEL_FILE
            and matches(weights, MODEL_SHA256, MODEL_SIZE, cancel_event=cancel_event))


def optimized_unavailable(weights: Path | None, root: Path | None = None, *, cancel_event=None) -> str | None:
    """None when these weights start on the optimized runtime, else why they do not."""
    runtime = optimized()
    if runtime is None:
        return "The optimized runtime is qualified only on Apple Silicon macOS."
    if not verified_default(weights, cancel_event=cancel_event):
        return "The optimized runtime is qualified only for the verified Default model (Qwen3.5-4B Q4_K_M)."
    return optimized_install_problem(root, cancel_event=cancel_event)


def optimized_install_problem(root: Path | None = None, *, cancel_event=None) -> str | None:
    """Check the pinned Metal installation independently of model and draft eligibility."""
    runtime = optimized()
    if runtime is None:
        return "The optimized runtime is qualified only on Apple Silicon macOS."
    try:
        directory = local_path(runtime.directory, root)
    except (OSError, RuntimeError):
        return f"The optimized llama.cpp {OPTIMIZED_TAG} runtime is unavailable."
    executable = directory / _executable_path().name
    if (not installed(runtime, root) or not os.access(executable, os.X_OK)
            or not all(matches(directory / n, s, cancel_event=cancel_event) for n, s in OPTIMIZED_LIBS.items())):
        return f"The optimized llama.cpp {OPTIMIZED_TAG} runtime is not installed or failed verification; run `{_install_hint()}`."
    return None
