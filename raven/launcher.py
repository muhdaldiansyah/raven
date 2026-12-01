"""Select local assets and own one managed inference process."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import platform
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import time

from .contracts import RavenError
from .model import DEFAULT_MODEL, LocalModel

_ROOT = Path(__file__).resolve().parent.parent
_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60
_KAPITSA = Path("bin/kapitsa/kapitsa")
_MLX_HOME = Path("models/kapitsa")


def _apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def _engine(value: str | None, gguf: Path | None, server: Path | None) -> str:
    if value is not None:
        return value
    if gguf is None and server is None and _apple_silicon() and (_ROOT / _KAPITSA).exists():
        return "kapitsa"
    return "llama"


def _local(path: Path) -> Path:
    resolved = (_ROOT / path).resolve()
    if not resolved.is_relative_to(_ROOT):
        raise RavenError("runtime", f"Workspace asset points outside Raven ({path})")
    return resolved


def _configuration(engine: str, gguf: Path | None, server: Path | None,
                   port: int, alias: str) -> tuple[list[str], dict[str, str], str, str]:
    if engine == "kapitsa":
        if not _apple_silicon():
            raise RavenError("runtime", "Kapitsa requires macOS on Apple Silicon")
        executable = _local(_KAPITSA)
        home = _local(_MLX_HOME)
        pack = home / "models" / "qwen3.5-4b-4bit"
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
                     "model.safetensors", "mtp.safetensors", "dflash2/config.json", "dflash2/model.safetensors"):
            asset = _local(pack / name)
            if not asset.is_file() or not os.access(asset, os.R_OK):
                raise RavenError("runtime", f"Missing Kapitsa model asset ({name})")
        args = ["serve", "--model", str(pack), "--model-id", alias, "--private", "--port", str(port),
                "--context", "8192", "--slots", "2", "--disk-cache", "4G", "--dflash", "auto",
                "--profile", "precise", "--idle-unload", "0"]
        env = {"HOME": str(Path.home()), "PATH": "/usr/bin:/bin", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
               "KAPITSA_HOME": str(home), "KAPITSA_NO_AUTO_UPDATE": "1"}
        label, provider = DEFAULT_MODEL, "Kapitsa"
    else:
        executable = _local(Path("bin/llama-server")) if server is None else server.expanduser().resolve()
        if gguf is None:
            candidates = [path for path in _local(Path("models")).glob("*")
                          if path.suffix.lower() == ".gguf" and path.is_file()]
            if len(candidates) != 1:
                raise RavenError("runtime", "Place one GGUF file in models/ or choose one with --gguf PATH")
            weights = _local(candidates[0])
        else:
            weights = gguf.expanduser().resolve()
        if weights.suffix.lower() != ".gguf" or not weights.is_file():
            raise RavenError("runtime", f"The GGUF file is unavailable ({weights})")
        args = ["-m", str(weights), "--host", _HOST, "--port", str(port), "--alias", alias,
                "--parallel", "1", "--ctx-size", "8192", "--jinja", "--offline", "--no-context-shift",
                "--reasoning", "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui"]
        env = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
        label, provider = weights.stem, "llama.cpp"
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError("runtime", f"The {provider} executable is unavailable ({executable})")
    return [str(executable), *args], env, label, provider


def _wait_ready(child: subprocess.Popen, model: LocalModel) -> None:
    deadline = time.monotonic() + _STARTUP_SECONDS
    while (left := deadline - time.monotonic()) > 0:
        if (code := child.poll()) is not None:
            raise RavenError("runtime", f"The model server exited with code {code} before it was ready")
        try:
            model.verify(min(0.5, left), require_health=True)
        except RavenError as error:
            if error.code not in ("unavailable", "timeout"):
                raise
        else:
            if child.poll() is None:
                return
        time.sleep(0.1)
    raise RavenError("timeout", f"The model did not become ready within {_STARTUP_SECONDS} seconds")


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=4)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        child.kill()
        child.wait()


@contextmanager
def managed(engine: str | None, gguf: Path | None = None, server: Path | None = None):
    engine = _engine(engine, gguf, server)
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        port = probe.getsockname()[1]
    # A server already on the chosen port cannot satisfy this session's identity check.
    alias = "raven-" + secrets.token_hex(12)
    command, env, label, provider = _configuration(engine, gguf, server, port, alias)
    private = _local(Path(".raven"))
    private.mkdir(mode=0o700, exist_ok=True)
    with (private / "runtime.lock").open("a") as lock, TemporaryFile() as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RavenError("conflict", "This workspace already has a managed model server") from error
        print(f"Loading {provider}...", file=sys.stderr, flush=True)
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 env=env, start_new_session=True)
        try:
            model = LocalModel(f"http://{_HOST}:{port}/v1/chat/completions", alias, exited=child.poll)
            try:
                _wait_ready(child, model)
            except RavenError as error:
                offset = max(0, os.fstat(log.fileno()).st_size - 4096)
                detail = os.pread(log.fileno(), 4096, offset).decode("utf-8", errors="replace").strip()
                if detail:
                    raise RavenError(error.code, f"{error}\n{detail}") from error
                raise
            yield model, label, provider
        finally:
            _stop(child)
