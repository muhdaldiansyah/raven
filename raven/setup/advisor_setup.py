"""Optional installation-time advisor setup; core Raven must work without it."""
from pathlib import Path
import json
import shutil
import subprocess
import sys

from raven.errors import RavenError
from raven.models import advisor, advisor_cache, advisor_provider, recommendation
from raven.paths import _ROOT, local_path, workspace_lock

DBGPU_VERSION = "2025.12"
INSTALL_TIMEOUT = 180
PROFILES = ("fast", "usable")
STAMP = ".raven-advisor-installed.json"


def _stamp():
    return {"whichllm": advisor.VERSION, "dbgpu": DBGPU_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}"}


def _valid_environment(root):
    directory = local_path(advisor_provider.ADVISOR_DIR, root)
    python = advisor_provider.provider_python(root)
    try:
        with (directory / STAMP).open("rb") as handle:
            if json.loads(handle.read(4097)) != _stamp():
                return False
        if not python.is_file():
            return False
        script = ("from importlib.metadata import version; "
                  f"assert version('whichllm') == {advisor.VERSION!r}; "
                  f"assert version('dbgpu') == {DBGPU_VERSION!r}; "
                  "import whichllm.cli")
        subprocess.run([str(python), "-I", "-B", "-c", script],
                       check=True, timeout=20, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _install_environment(root):
    # Virtual environments contain absolute paths; build at the final path.
    # Move an older environment aside and restore it on any failed build.
    directory = local_path(advisor_provider.ADVISOR_DIR, root)
    backup = directory.with_name(directory.name + ".previous")
    if backup.exists():
        if directory.exists():
            raise RavenError("Advisor installation recovery required; previous environment preserved")
        backup.rename(directory)
    moved_old = False
    if directory.exists():
        directory.rename(backup)
        moved_old = True
    try:
        subprocess.run([sys.executable, "-m", "venv", str(directory)],
                       check=True, timeout=60, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        python = advisor_provider.provider_python(root)
        # Only dbgpu requires a source distribution; pin it explicitly.
        subprocess.run([str(python), "-m", "pip", "--isolated", "install",
                        "--no-input", "--disable-pip-version-check", "--only-binary=:all:",
                        "--no-binary=dbgpu", "--index-url", "https://pypi.org/simple",
                        f"whichllm=={advisor.VERSION}", f"dbgpu[fuzz]=={DBGPU_VERSION}"],
                       check=True, timeout=INSTALL_TIMEOUT, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (directory / STAMP).write_text(json.dumps(_stamp()) + "\n", encoding="utf-8")
        if not _valid_environment(root):
            raise RavenError("Advisor dependency verification failed")
    except BaseException:
        if directory.exists():
            shutil.rmtree(directory)
        if moved_old:
            backup.rename(directory)
        raise
    if moved_old:
        shutil.rmtree(backup, ignore_errors=True)


def prepare_advisor(root: Path = _ROOT, *, force: bool = False) -> bool:
    """Refresh missing/expired profiles at installation, never at normal startup.

    The installer owns the workspace lock here; successful per-profile caches
    survive a failure in the other profile. No model weights are acquired.
    """
    try:
        with workspace_lock(root):
            needed = [p for p in PROFILES if force or advisor_cache.load(p, root) is None]
            if not needed:
                if _valid_environment(root):
                    print("Model recommendations: cached.", file=sys.stderr, flush=True)
                    return True
                # Cached recommendations alone are not enough for fresh hardware
                # checks at acquisition. Repair the provider without refreshing.
                print("Repairing optional model advisor environment...", file=sys.stderr, flush=True)
                _install_environment(root)
                return True
            print("Preparing optional hardware-aware model recommendations...", file=sys.stderr, flush=True)
            if not _valid_environment(root):
                _install_environment(root)
            ok = True
            for profile in needed:
                try:
                    snapshot = advisor_provider.discover(profile, root)
                    advisor_cache.save(snapshot, root)
                    category = recommendation.FAST if profile == "fast" else recommendation.BEST_QUALITY
                    mode = "cpu" if "--cpu-only" in advisor_provider.command(profile, root) else "metal"
                    results = recommendation.select(snapshot, category, runtime_mode=mode,
                        disk_free_bytes=shutil.disk_usage(root).free)
                    print(f"Model recommendations ({category}): {len(results.recommendations)} estimated candidates.",
                          file=sys.stderr, flush=True)
                except (OSError, ValueError, RavenError, subprocess.SubprocessError):
                    ok = False
                    print(f"Model recommendations ({profile}) unavailable; existing cache preserved.",
                          file=sys.stderr, flush=True)
            return ok
    except (OSError, ValueError, RavenError, subprocess.SubprocessError):
        print("Optional model advisor unavailable; Default and Custom remain available.",
              file=sys.stderr, flush=True)
        return False
