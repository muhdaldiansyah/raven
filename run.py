"""Run Raven with a local llama-server owned by this invocation."""

import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import time

from raven.__main__ import main as raven_main

_ROOT = Path(__file__).resolve().parent
_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60


def _server_path(value: Path | None) -> Path:
    candidates = (value,) if value is not None else (
        _ROOT / "bin" / "llama-server",
        shutil.which("llama-server"),
        Path.home() / "llama.cpp" / "build" / "bin" / "llama-server",
    )
    for candidate in candidates:
        if candidate is not None:
            path = Path(candidate).expanduser().resolve()
            if path.is_file() and os.access(path, os.X_OK):
                return path
    if value is not None:
        raise RuntimeError(f"The server executable is unavailable or cannot be run ({value}).")
    raise RuntimeError("Install llama-server, place its runtime in bin/, or pass --server PATH.")


def _model_path(value: Path | None) -> Path:
    candidates = [value.expanduser()] if value is not None else list((_ROOT / "models").glob("*"))
    models = [path for path in candidates if path.suffix.lower() == ".gguf" and path.is_file()]
    if len(models) == 1:
        return models[0].resolve()
    if models:
        raise RuntimeError("More than one model is available. Choose one with --gguf PATH.")
    if value is not None:
        raise RuntimeError(f"The GGUF file is unavailable ({value}).")
    raise RuntimeError("Place a GGUF model in models/ or pass --gguf PATH.")


def _get(port: int, path: str) -> dict:
    with closing(HTTPConnection(_HOST, port, timeout=0.5)) as connection:
        connection.request("GET", path)
        with connection.getresponse() as response:
            if response.status == 200:
                value = json.loads(response.read(65_536))
                if isinstance(value, dict):
                    return value
    return {}


def _wait_ready(child: subprocess.Popen, port: int, alias: str) -> None:
    deadline = time.monotonic() + _STARTUP_SECONDS
    while time.monotonic() < deadline:
        if (code := child.poll()) is not None:
            raise RuntimeError(f"llama-server exited with code {code} before the model was ready.")
        try:
            if _get(port, "/health").get("status") == "ok":
                models = _get(port, "/v1/models").get("data")
                if isinstance(models, list) and any(
                    isinstance(model, dict) and model.get("id") == alias for model in models
                ) and child.poll() is None:
                    return
        except (OSError, HTTPException, ValueError):
            pass
        time.sleep(0.1)
    raise RuntimeError(f"The model did not become ready within {_STARTUP_SECONDS} seconds.")


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=4)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        child.kill()
        child.wait()


def _run_prompts(child: subprocess.Popen, port: int, alias: str, prompt: str | None) -> int:
    cli = ["--endpoint", f"http://{_HOST}:{port}/v1/chat/completions", "--model", alias, "--"]
    if prompt is not None:
        return raven_main([*cli, prompt])

    print("Ready. Enter a prompt or type /quit.", file=sys.stderr)
    while child.poll() is None:
        try:
            prompt = input("Raven> ")
        except EOFError:
            return 0
        if prompt.strip() == "/quit":
            return 0
        if child.poll() is None and prompt.strip() and raven_main([*cli, prompt]) == 130:
            return 130
    raise RuntimeError("llama-server stopped during the session.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start a local Raven session")
    parser.add_argument("prompt", nargs="?", help="send one prompt and exit")
    parser.add_argument("--server", type=Path, metavar="PATH", help="path to llama-server")
    parser.add_argument("--gguf", type=Path, metavar="PATH", help="path to a GGUF model")
    args = parser.parse_args(argv)

    try:
        server, model = _server_path(args.server), _model_path(args.gguf)
        with socket.socket() as probe:
            probe.bind((_HOST, 0))
            port = probe.getsockname()[1]
        # Match a per-launch alias before sending prompts to the chosen port.
        alias = "raven-" + secrets.token_hex(8)
        command = [str(server), "-m", str(model), "--host", _HOST, "--port", str(port), "--alias", alias,
                   "--parallel", "1", "--ctx-size", "8192", "--jinja", "--offline", "--no-context-shift",
                   "--reasoning", "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui"]
        environment = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
        print(f"Loading {model.name}...", file=sys.stderr, flush=True)
        with TemporaryFile() as log:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     env=environment, start_new_session=True)
            try:
                _wait_ready(child, port, alias)
                return _run_prompts(child, port, alias, args.prompt)
            except RuntimeError:
                offset = max(0, os.fstat(log.fileno()).st_size - 4096)
                detail = os.pread(log.fileno(), 4096, offset).decode("utf-8", errors="replace").strip()
                if detail:
                    print(detail, file=sys.stderr)
                raise
            finally:
                _stop(child)
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError) as error:
        print(f"Raven launcher - {error}", file=sys.stderr)
        return 1


def _interrupt(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _interrupt)
    signal.signal(signal.SIGHUP, _interrupt)
    raise SystemExit(main())
