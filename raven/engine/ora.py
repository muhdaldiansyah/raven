"""Measured Qwen4 Ora 2.6 bpw split on a 16 GB Apple M2."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from raven.errors import RavenError
from raven.models.registry import ADVANCED_MODEL, ModelArtifact
from raven.paths import _OPTIMIZED_DIR, _executable_path, local_path
from . import runtime

_SHARDS = (
    (11868602656, "76d60580d7a213024e579e729b12a2d9405ed359b08aa3073ef8094617738558"),
    (11520258240, "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4"),
)
_FILTER = Path("bin/ora-b13368.dylib")
_FILTER_SHA256 = "410c8af19f1a698d6c1c0996258ddbf145811121994583362f7cad1c8fee30e0"
_SERVER = "b98ac18a32c1f421253cdf26b304884469a9f40f585d1bab8579544ca3a3108f"


def _reference_mac() -> bool:
    try:
        info = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize"], text=True, timeout=2)
        return info.splitlines() == ["Apple M2", str(16 * 1024**3)]
    except (OSError, subprocess.SubprocessError):
        return False


def supported(artifact: ModelArtifact, *, cancel_event=None) -> bool:
    if (artifact.name != ADVANCED_MODEL or not artifact.complete or len(artifact.files) != 2
            or runtime.optimized() is None or not _reference_mac()):
        return False
    if any(p.stat().st_size != size for p, (size, _) in zip(artifact.files, _SHARDS)):
        return False
    if not local_path(_FILTER).is_file() or runtime.optimized_install_problem(cancel_event=cancel_event):
        return False
    exe = local_path(_OPTIMIZED_DIR / _executable_path().name)
    return runtime.matches(exe, _SERVER, cancel_event=cancel_event)


def verify_shards(artifact: ModelArtifact, *, cancel_event=None) -> None:
    if not all(runtime.matches(p, digest, size, cancel_event=cancel_event)
               for p, (size, digest) in zip(artifact.files, _SHARDS)):
        raise RavenError("Ora 2.6 bpw failed SHA-256 verification. Check both GGUF shards.")


def launch_environment(stack: ExitStack, env: dict[str, str], executable: str, *,
                       cancel_event=None) -> dict[str, str]:
    """Use the same verified, private copy for the version probe and the server."""
    if (runtime.optimized_install_problem(cancel_event=cancel_event)
            or not runtime.matches(Path(executable), _SERVER, cancel_event=cancel_event)):
        raise RavenError("The Ora runtime changed during verification.")
    with local_path(_FILTER).open("rb") as source:
        data = source.read(65537)
    if len(data) > 65536 or hashlib.sha256(data).hexdigest() != _FILTER_SHA256:
        raise RavenError("Ora startup filter failed verification. Check bin/ora-b13368.dylib.")
    directory = stack.enter_context(TemporaryDirectory(prefix="raven-ora-"))
    library = Path(directory).resolve() / "startup.dylib"
    if os.pathsep in str(library):
        raise RavenError("Ora needs a temporary directory without a path list separator.")
    with library.open("xb") as target:
        target.write(data)
    child_env = dict(env, DYLD_INSERT_LIBRARIES=str(library))
    try:
        version = subprocess.check_output([executable, "--version"], stderr=subprocess.STDOUT,
                                          env=child_env, timeout=2)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RavenError("Cannot load the Ora startup filter.") from exc
    if b"raven-ora: startup filter loaded" not in version or b"build 13368, commit 7b923e60a" not in version:
        raise RavenError("Ora startup filter or llama.cpp build was not confirmed.")
    return child_env


def verify_startup(log, context: int | None) -> None:
    # Read without moving the child's shared log offset.
    data = os.pread(log.fileno(), 1024 * 1024, 0)
    if data.count(b"raven-ora: skipped shard 1 WILLNEED") != 1:
        raise RavenError("The Ora prefetch filter did not confirm startup. Stopping the server.")
    if context != 4096:
        raise RavenError(f"Ora 20/20 requires 4096 context tokens, server reported {context!r}.")
