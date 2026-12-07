#!/usr/bin/env python3
"""Minimal self-contained local AI terminal chat backed by llama-server."""

import argparse
from collections.abc import Callable
from contextlib import contextmanager, suppress
import ctypes
from dataclasses import dataclass
import errno
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import queue
import secrets
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import threading
import time
from unicodedata import category

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_ROOT = Path(__file__).resolve().parent
_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60
_STOP_SECONDS = 4
_CANCEL_CONFIRM_SECONDS = 15.0
_CHAT_SECONDS = 180
_DEFAULT_MAX_TOKENS = 2048
_MAX_TOKENS_LIMIT = 4096
_PROMPT_BYTES = 16_384
_REQUEST_BYTES = 65_536
_REPLY_BYTES = 131_072
_STREAM_BYTES = 1_048_576
_LLAMA_DIR = Path("bin/llama")
_MODELS_DIR = Path("models")
_RUNTIME_LOCK = "runtime.lock"
_TUI_VERSION = "3.0.52"
_TUI_DIR = Path(".raven") / f"tui-{_TUI_VERSION}"
_SYSTEM_PROMPT = (
    "You are Raven, a helpful local AI assistant. "
    "Answer directly using only the provided prompt; "
    "you have no tools, file access, web access, or conversation memory."
)


class RavenError(RuntimeError):
    """Operational error shown directly to the user."""


@dataclass(frozen=True)
class Reply:
    text: str
    finish: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    decode_tps: float | None = None


# ---------------------------------------------------------------------------
# 1. Asset discovery, validation, and workspace lock
# ---------------------------------------------------------------------------

def _install_hint() -> str:
    return "python install.py" if os.name == "nt" else "python3 install.py"


def _executable_path() -> Path:
    return _LLAMA_DIR / ("llama-server.exe" if os.name == "nt" else "llama-server")


def local_path(path: Path, root: Path | None = None) -> Path:
    base = (_ROOT if root is None else root).resolve()
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise RavenError(f"Workspace asset points outside Raven ({path})")
    return resolved


def validate_gguf(path: Path) -> None:
    if not path.is_file() or not os.access(path, os.R_OK):
        raise RavenError(f"Invalid or unreadable GGUF model ({path})")
    try:
        with path.open("rb") as handle:
            header = handle.read(24)
    except OSError as error:
        raise RavenError(f"Failed to read GGUF model ({path}): {error}") from error
    if len(header) < 24 or header[:4] != b"GGUF" or int.from_bytes(header[4:8], "little") not in (1, 2, 3):
        raise RavenError(f"Invalid or corrupted GGUF model ({path})")


def inspect_models(root: Path | None = None) -> Path | None:
    models_dir = local_path(_MODELS_DIR, root)
    if not models_dir.is_dir():
        return None
    candidates = sorted(p for p in models_dir.iterdir() if p.suffix.lower() == ".gguf")
    if not candidates:
        return None
    if len(candidates) > 1:
        raise RavenError("Multiple GGUF files found in models/; keep only one.")
    return local_path(candidates[0], root)


def _server_command(port: int, alias: str) -> tuple[list[str], dict[str, str], str]:
    executable = local_path(_executable_path())
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({executable}). Run `{_install_hint()}` first.")
    weights = inspect_models()
    if weights is None:
        raise RavenError(f"Missing GGUF model in models/. Run `{_install_hint()}` first.")
    validate_gguf(weights)
    command = [
        str(executable), "-m", str(weights),
        "--host", _HOST, "--port", str(port), "--alias", alias,
        "--parallel", "1", "--ctx-size", "8192",
        "--jinja", "--offline", "--no-context-shift",
        "--reasoning", "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui",
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
    if sys.platform.startswith("linux"):
        lib_dir = str(executable.parent)
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    return command, env, weights.stem


@contextmanager
def workspace_lock(root: Path | None = None, *, busy_message: str | None = None):
    private = local_path(Path(".raven"), root)
    private.mkdir(mode=0o700, exist_ok=True)
    with open(private / _RUNTIME_LOCK, "a+b") as lock:
        locked = False
        if os.name == "nt":
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EDEADLK):
                    raise
        else:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except BlockingIOError:
                pass
        if not locked:
            raise RavenError(busy_message or (
                "Another Raven session or installation is already running in this workspace. "
                "Close it and try again."
            ))
        try:
            yield lock
        finally:
            if os.name == "nt":
                with suppress(OSError):
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


# ---------------------------------------------------------------------------
# 2. Managed llama-server lifecycle
# ---------------------------------------------------------------------------

class _WinBasicLimit(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
    ]


class _WinExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _WinBasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _win_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes, k32.CreateJobObjectW.restype = [ctypes.c_void_p, ctypes.c_wchar_p], ctypes.c_void_p
    k32.SetInformationJobObject.argtypes, k32.SetInformationJobObject.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32], ctypes.c_int
    k32.AssignProcessToJobObject.argtypes, k32.AssignProcessToJobObject.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [ctypes.c_void_p], ctypes.c_int
    return k32


def _attach_windows_job(child: subprocess.Popen) -> int | None:
    """Bind llama-server.exe to a kill-on-close Job Object on Windows."""
    if os.name != "nt":
        return None
    k32 = _win_kernel32()
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise RavenError(f"Failed to create Windows Job Object (error {ctypes.get_last_error()})")
    info = _WinExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        err = ctypes.get_last_error()
        k32.CloseHandle(job)
        raise RavenError(f"Failed to configure Windows Job Object (error {err})")
    if not k32.AssignProcessToJobObject(job, int(child._handle)):
        err = ctypes.get_last_error()
        k32.CloseHandle(job)
        if child.poll() is not None:
            return None
        raise RavenError(f"Failed to assign llama-server.exe to Windows Job Object (error {err})")
    return job


def _close_windows_job(job: int | None) -> None:
    if job is not None and os.name == "nt":
        with suppress(OSError, AttributeError):
            _win_kernel32().CloseHandle(job)


def _read_tail(log, limit: int = 4096) -> str:
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - limit))
    return log.read(limit).decode("utf-8", errors="replace").strip()


def _http_get_json(port: int, path: str, timeout: float) -> tuple[int, object]:
    conn = HTTPConnection(_HOST, port, timeout=max(0.05, timeout))
    try:
        conn.request("GET", path)
        with conn.getresponse() as resp:
            raw = resp.read(_REPLY_BYTES + 1)
            if len(raw) > _REPLY_BYTES:
                raise RavenError("Local server control response exceeded byte limit")
            return resp.status, json.loads(raw.decode("utf-8"))
    finally:
        conn.close()


def _wait_ready(child: subprocess.Popen, port: int, alias: str) -> None:
    deadline = time.monotonic() + _STARTUP_SECONDS
    while (left := deadline - time.monotonic()) > 0:
        if (code := child.poll()) is not None:
            raise RavenError(f"The model server exited with code {code} before it was ready")
        try:
            status, doc = _http_get_json(port, "/health", min(0.5, left))
            if status == 200 and isinstance(doc, dict) and doc.get("status") == "ok":
                m_status, models = _http_get_json(port, "/v1/models", min(2.0, max(0.2, deadline - time.monotonic())))
                if child.poll() is not None:
                    continue
                ids = (
                    [m["id"] for m in models["data"] if isinstance(m, dict) and isinstance(m.get("id"), str)]
                    if m_status == 200 and isinstance(models, dict) and isinstance(models.get("data"), list)
                    else None
                )
                if ids != [alias]:
                    raise RavenError("A different server responded on the selected local port")
                return
        except (OSError, HTTPException, TimeoutError, ValueError):
            pass
        time.sleep(0.1)
    raise RavenError(f"The model did not become ready within {_STARTUP_SECONDS} seconds")


def _confirm_idle(port: int, child: subprocess.Popen, timeout: float | None = None) -> None:
    deadline = time.monotonic() + (_CANCEL_CONFIRM_SECONDS if timeout is None else timeout)
    while (left := deadline - time.monotonic()) > 0:
        if child.poll() is not None:
            raise RavenError("The model server exited while cancelling the request")
        try:
            status, doc = _http_get_json(port, "/slots", min(0.5, left))
            if status == 200 and isinstance(doc, list):
                if all(isinstance(s, dict) and not s.get("is_processing", False) for s in doc):
                    return
            elif status == 404:
                h_status, h_doc = _http_get_json(port, "/health", min(0.5, left))
                if h_status == 200 and isinstance(h_doc, dict) and h_doc.get("status") == "ok":
                    return
        except (OSError, HTTPException, TimeoutError, ValueError):
            pass
        time.sleep(0.05)
    raise RavenError("The model server did not release the cancelled request")


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except BaseException:
        child.kill()
        child.wait()
        raise


@contextmanager
def managed_server():
    with workspace_lock() as lock:
        with socket.socket() as probe:
            probe.bind((_HOST, 0))
            port = probe.getsockname()[1]
        alias = "raven-" + secrets.token_hex(12)
        command, env, label = _server_command(port, alias)
        job: int | None = None
        child: subprocess.Popen | None = None
        with TemporaryFile() as log:
            print("Loading llama-server...", file=sys.stderr, flush=True)
            popen_kwargs = (
                {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                if os.name == "nt"
                else {"start_new_session": True, "pass_fds": (lock.fileno(),)}
            )
            child = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                env=env, **popen_kwargs,
            )
            try:
                job = _attach_windows_job(child)
                try:
                    _wait_ready(child, port, alias)
                except RavenError as error:
                    detail = _read_tail(log)
                    raise RavenError(f"{error}\n{detail}" if detail else str(error)) from error
                yield port, alias, child, label
            finally:
                try:
                    _stop(child)
                finally:
                    _close_windows_job(job)


# ---------------------------------------------------------------------------
# 3. Bounded streaming SSE inference
# ---------------------------------------------------------------------------

def _iter_sse_events(response):
    parts, total = [], 0
    while line := response.readline(min(_REPLY_BYTES, _STREAM_BYTES - total) + 1):
        total += len(line)
        if len(line) > _REPLY_BYTES or total > _STREAM_BYTES:
            raise RavenError("The model server stream exceeded the byte limit")
        line = line.rstrip(b"\r\n")
        if not line and parts:
            yield b"\n".join(parts)
            parts.clear()
        elif line.startswith(b"data:"):
            parts.append(line[5:].removeprefix(b" "))


def _update_metrics(chunk: dict, finish: str | None,
                    current: tuple[int | None, int | None, float | None]):
    in_tok, out_tok, tps = current
    if isinstance(usage := chunk.get("usage"), dict):
        if type(p := usage.get("prompt_tokens")) is int and p >= 0:
            in_tok = p
        if type(c := usage.get("completion_tokens")) is int and c >= 0:
            out_tok = c
    if finish is not None and isinstance(timings := chunk.get("timings"), dict):
        rate = timings.get("predicted_per_second")
        if type(rate) in (int, float) and math.isfinite(rate) and rate > 0:
            tps = float(rate)
    return in_tok, out_tok, tps


def _parse_sse_chunk(raw_event: bytes, alias: str,
                     finish: str | None) -> tuple[str | None, str | None, dict]:
    try:
        chunk = json.loads(raw_event.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise RavenError("The model server returned malformed stream JSON") from error
    if not isinstance(chunk, dict):
        raise RavenError("The model server returned an invalid stream event")
    if "error" in chunk:
        raise RavenError("The model server reported an error during generation")
    if chunk.get("model") != alias:
        raise RavenError("The stream did not match the managed model identity")

    choices = chunk.get("choices")
    if not isinstance(choices, list) or len(choices) > 1:
        raise RavenError("The model server returned invalid choices in stream")
    if not choices:
        return None, finish, chunk

    choice = choices[0]
    delta = choice.get("delta") if isinstance(choice, dict) else None
    if (finish is not None or not isinstance(delta, dict)
            or choice.get("index", 0) != 0 or delta.get("role") not in (None, "assistant")):
        raise RavenError("The model server returned an invalid stream delta")
    reason = choice.get("finish_reason")
    if (reason == "tool_calls" or delta.get("tool_calls") not in (None, [])
            or delta.get("function_call") is not None):
        raise RavenError("Unsupported tool-call output from model server")
    if reason not in (None, "stop", "length"):
        raise RavenError(f"Unsupported finish reason from model server: {reason}")
    content = delta.get("content")
    if content is not None and (not isinstance(content, str) or "\0" in content):
        raise RavenError("The model server returned invalid text content")
    return content, reason, chunk


def stream_chat(port: int, alias: str, prompt: str, *,
                max_tokens: int = _DEFAULT_MAX_TOKENS,
                on_text: Callable[[str], None] | None = None,
                child_poll: Callable[[], int | None] | None = None,
                timeout_seconds: float = _CHAT_SECONDS,
                cancel_event: threading.Event | None = None) -> Reply:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    if not isinstance(prompt, str) or not prompt or "\0" in prompt:
        raise RavenError("Prompt must be non-empty UTF-8 text")
    try:
        if len(prompt.encode("utf-8")) > _PROMPT_BYTES:
            raise RavenError(f"Prompt exceeds {_PROMPT_BYTES} bytes")
    except UnicodeError as error:
        raise RavenError("Prompt must be valid UTF-8 text") from error
    if type(max_tokens) is not int or not 1 <= max_tokens <= _MAX_TOKENS_LIMIT:
        raise RavenError(f"max_tokens must be between 1 and {_MAX_TOKENS_LIMIT}")

    body = json.dumps({
        "model": alias,
        "messages": [{"role": "system", "content": _SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
        "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True},
        "temperature": 0, "seed": 271828, "n": 1, "cache_prompt": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > _REQUEST_BYTES:
        raise RavenError("The request exceeds the transport byte limit")

    deadline = time.monotonic() + timeout_seconds
    events: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=64)
    cancelled = threading.Event()
    sock_lock = threading.Lock()
    active_sock: list[socket.socket | None] = [None]

    def _put(item: tuple[str, object]) -> None:
        while not cancelled.is_set():
            try:
                events.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def _abort_socket() -> None:
        cancelled.set()
        with sock_lock:
            sock = active_sock[0]
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    def _worker() -> None:
        conn = HTTPConnection(_HOST, port, timeout=max(0.1, deadline - time.monotonic()))
        try:
            conn.connect()
            with sock_lock:
                active_sock[0] = conn.sock
                if cancelled.is_set():
                    return
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raw_err = response.read(_REPLY_BYTES)
                    if response.status == 400:
                        with suppress(ValueError, UnicodeError, AttributeError):
                            info = json.loads(raw_err.decode("utf-8")).get("error", {})
                            if any(info.get(k) in ("exceed_context_size", "exceed_context_size_error", "context_length_exceeded")
                                   for k in ("type", "code")):
                                raise RavenError("The request exceeds the model context size")
                    raise RavenError(f"The model server returned HTTP {response.status}")
                if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
                    raise RavenError("The model server did not return an SSE stream")

                fragments: list[str] = []
                text_bytes = 0
                finish: str | None = None
                metrics: tuple[int | None, int | None, float | None] = (None, None, None)

                for raw_event in _iter_sse_events(response):
                    if cancelled.is_set():
                        return
                    if raw_event == b"[DONE]":
                        if finish is None:
                            break
                        full = "".join(fragments)
                        if not full:
                            raise RavenError("The model stopped without returning any text")
                        _put(("done", Reply(full, finish, *metrics)))
                        return
                    content, finish, chunk = _parse_sse_chunk(raw_event, alias, finish)
                    if content is not None:
                        try:
                            text_bytes += len(content.encode("utf-8"))
                        except UnicodeError as error:
                            raise RavenError("The model server returned invalid UTF-8 text") from error
                        if text_bytes > _REPLY_BYTES:
                            raise RavenError("The model response exceeded the byte limit")
                        if content:
                            fragments.append(content)
                            _put(("text", content))
                    metrics = _update_metrics(chunk, finish, metrics)
                raise RavenError("The model stream closed before completion")
        except RavenError as error:
            _put(("error", error))
        except TimeoutError:
            _put(("error", RavenError("The request timed out")))
        except (OSError, HTTPException) as error:
            _put(("error", RavenError(f"Connection to model server failed: {error}")))
        except Exception as error:
            _put(("error", RavenError(f"Unexpected stream error: {error}")))
        finally:
            with sock_lock:
                active_sock[0] = None
            conn.close()

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            left = deadline - time.monotonic()
            if left <= 0:
                _abort_socket()
                raise RavenError("The request timed out")
            if child_poll is not None and (code := child_poll()) is not None:
                _abort_socket()
                raise RavenError(f"The managed model server exited with code {code}")
            try:
                kind, value = events.get(timeout=min(0.2, left))
            except queue.Empty:
                if not worker.is_alive() and events.empty():
                    raise RavenError("The response stream worker stopped unexpectedly")
                continue
            if kind == "text":
                if on_text is not None:
                    on_text(value)
            elif kind == "done":
                return value
            elif kind == "error":
                raise value
    except BaseException:
        _abort_socket()
        raise
    finally:
        worker.join(timeout=1.0)


# ---------------------------------------------------------------------------
# 4. Minimal terminal interface
# ---------------------------------------------------------------------------

def _sanitize(value: str) -> str:
    return "".join(
        ch if ch in ("\n", "\t") or not category(ch).startswith("C")
        else f"\\u{{{ord(ch):x}}}"
        for ch in value
    )


def _interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"


def _load_tui() -> None:
    target = local_path(_TUI_DIR)
    if target.is_dir() and str(target) not in sys.path:
        sys.path.insert(0, str(target))
    try:
        import prompt_toolkit
        if prompt_toolkit.__version__ != _TUI_VERSION:
            raise ImportError("Unexpected prompt_toolkit version")
    except ImportError as error:
        raise RavenError(f"Terminal UI dependency is missing. Run {_install_hint()} first.") from error


def _format_footer(elapsed: float, reply: Reply) -> str:
    parts = [f"{elapsed:.2f}s"]
    if reply.decode_tps is not None:
        parts.append(f"{reply.decode_tps:.1f} tok/s")
    if reply.input_tokens is not None:
        parts.append(f"{reply.input_tokens} in")
    if reply.output_tokens is not None:
        parts.append(f"{reply.output_tokens} out")
    return " | ".join(parts)


def _run_turn(port: int, alias: str, child: subprocess.Popen, prompt: str, *,
              interactive: bool = False, max_tokens: int = _DEFAULT_MAX_TOKENS) -> int:
    terminal = sys.stdout.isatty()
    streamed, last = False, ""

    def show(fragment: str) -> None:
        nonlocal streamed, last
        clean = _sanitize(fragment)
        if not clean:
            return
        if not streamed and interactive:
            print()
        streamed, last = True, clean[-1]
        print(clean, end="", flush=True)

    started = time.monotonic()
    try:
        reply = stream_chat(
            port, alias, prompt,
            max_tokens=max_tokens,
            on_text=show if terminal else None,
            child_poll=child.poll,
        )
    except (KeyboardInterrupt, RavenError) as exc:
        if last and last != "\n":
            print(flush=True)
        if streamed:
            print("[Incomplete response]", file=sys.stderr, flush=True)
        if isinstance(exc, KeyboardInterrupt):
            print("Cancelled.", file=sys.stderr, flush=True)
            if interactive:
                _confirm_idle(port, child)
            return 130
        print(_sanitize(f"Error: {exc}"), file=sys.stderr, flush=True)
        if interactive and "timed out" in str(exc):
            _confirm_idle(port, child)
        return 1

    elapsed = time.monotonic() - started
    if terminal:
        if last and last != "\n":
            print(flush=True)
    else:
        output = _sanitize(reply.text)
        sys.stdout.write(output if output.endswith("\n") else output + "\n")
        sys.stdout.flush()

    status = 0
    if reply.finish == "length":
        print("[Truncated response] Output token limit reached.", file=sys.stderr, flush=True)
        status = 1
    if terminal or interactive:
        print(f"\n{_format_footer(elapsed, reply)}\n")
    return status


def _plain_interactive(port: int, alias: str, child: subprocess.Popen, label: str, *,
                 max_tokens: int = _DEFAULT_MAX_TOKENS) -> int:
    print(f"Raven ({_sanitize(label)})\nType /help for commands.\n")
    while True:
        try:
            prompt = input("> ")
        except EOFError:
            return 0
        command = prompt.strip().casefold()
        if command in ("/quit", "/exit"):
            return 0
        if command == "/help":
            print("/quit or /exit closes Raven.\nCtrl-C cancels a response or exits at the prompt.\n")
            continue
        if not command:
            continue
        _run_turn(port, alias, child, prompt, interactive=True, max_tokens=max_tokens)
        if child.poll() is not None:
            return 1


def _tui(port, alias, child, label, *, max_tokens):
    _load_tui()
    from prompt_toolkit.application import Application
    from prompt_toolkit.document import Document
    from prompt_toolkit.filters import has_focus
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import Dimension, HSplit, Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.output import ColorDepth
    from prompt_toolkit.styles import Style
    from prompt_toolkit.widgets import TextArea

    transcript = TextArea(read_only=True, scrollbar=True, height=Dimension(weight=1))
    composer = TextArea(prompt="> ", height=Dimension(min=1, preferred=3, max=3))
    label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    status, fatal = "Ready", ""
    worker = None
    cancel = threading.Event()
    keys = KeyBindings()

    def append(text):
        buffer = transcript.buffer
        old = buffer.document
        joined = old.text + _sanitize(text)
        cut = max(0, len(joined) - 262144)
        cursor = len(joined) if old.is_cursor_at_the_end or not app.layout.has_focus(transcript) else old.cursor_position
        buffer.set_document(Document(joined[cut:], max(0, cursor - cut)), bypass_readonly=True)
        app.invalidate()

    def finish(message, error=""):
        nonlocal status, fatal
        append(message + "\n\n")
        status = "Ready"
        if error:
            fatal = error
            app.exit(result=1)

    @keys.add("enter", filter=has_focus(composer))
    def submit(event):
        nonlocal worker, status
        if status != "Ready":
            return
        prompt = composer.text
        if not prompt.strip():
            return
        composer.buffer.reset()
        command = prompt.strip().casefold()
        if command in ("/exit", "/quit"):
            event.app.exit(result=0)
            return
        if command == "/help":
            append("/quit or /exit closes Raven. Ctrl-C cancels a response or exits.\n"
                   "Alt+Enter adds a line; Tab switches focus; PgUp/PgDn scroll.\n\n")
            return
        append("> " + prompt + "\n\n")
        status = "Generating"
        cancel.clear()
        loop = event.app.loop

        def post(callback, *args):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(callback, *args)

        def generate():
            started = time.monotonic()
            try:
                reply = stream_chat(port, alias, prompt, max_tokens=max_tokens,
                                    on_text=lambda text: post(append, text), child_poll=child.poll,
                                    cancel_event=cancel)
                message = "\n" + _format_footer(time.monotonic() - started, reply)
                if reply.finish == "length":
                    message += "\n[Truncated response] Output token limit reached."
                post(finish, message)
            except (KeyboardInterrupt, RavenError) as error:
                message = "\n[Cancelled]" if isinstance(error, KeyboardInterrupt) else "\n[Incomplete response] " + str(error)
                try:
                    _confirm_idle(port, child)
                except Exception as exc:
                    post(finish, message, str(exc) or type(exc).__name__)
                else:
                    post(finish, message)
            except Exception as error:
                post(finish, "\n[Incomplete response]", str(error) or type(error).__name__)

        worker = threading.Thread(target=generate)
        worker.start()

    @keys.add("escape", "enter", filter=has_focus(composer))
    def newline(event):
        composer.buffer.insert_text("\n")

    @keys.add("c-c", eager=True)
    def interrupt(event):
        nonlocal status
        if status == "Ready":
            event.app.exit(result=130)
        else:
            status = "Cancelling"
            cancel.set()

    @keys.add("c-d")
    def eof(event):
        if status == "Ready":
            event.app.exit(result=0)

    @keys.add("tab")
    def focus(event):
        event.app.layout.focus(transcript if event.app.layout.has_focus(composer) else composer)

    @keys.add("pageup")
    @keys.add("pagedown")
    def scroll(event):
        event.app.layout.focus(transcript)
        height = max(1, event.app.output.get_size().rows - 7)
        if event.key_sequence[-1].key == "pageup":
            transcript.buffer.cursor_up(count=height)
        else:
            transcript.buffer.cursor_down(count=height)

    def line(text, style=""):
        return Window(FormattedTextControl(text), height=1, style=style)

    layout = Layout(HSplit([
        line(" Raven | " + label + " | llama.cpp local", "class:header"),
        transcript,
        Window(height=1, char="-", style="class:muted"),
        composer,
        line(lambda: f" {status} | Enter send | Alt+Enter newline | Ctrl-C cancel | Tab scroll", "class:muted"),
    ]), focused_element=composer)
    no_color = "NO_COLOR" in os.environ
    style = Style.from_dict({} if no_color else {"header": "bold", "muted": "#888888"})
    app = Application(layout=layout, key_bindings=keys, full_screen=True, style=style,
                      color_depth=ColorDepth.DEPTH_1_BIT if no_color else None,
                      min_redraw_interval=0.03)
    try:
        result = app.run()
    finally:
        cancel.set()
        if worker is not None and worker.ident is not None:
            worker.join()
    if fatal:
        print(_sanitize("Error: " + fatal), file=sys.stderr)
    return result


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("Error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(prog="run.py", description="Minimal local terminal AI chat")
    parser.add_argument("prompt", nargs="?", help="send one prompt or omit it for interactive chat")
    parser.add_argument(
        "--max-tokens", type=int, default=_DEFAULT_MAX_TOKENS, metavar="N",
        help=f"maximum output tokens (1-{_MAX_TOKENS_LIMIT}, default {_DEFAULT_MAX_TOKENS})",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.max_tokens <= _MAX_TOKENS_LIMIT:
        parser.error(f"--max-tokens must be between 1 and {_MAX_TOKENS_LIMIT}")

    signals = [sig for name in ("SIGTERM", "SIGHUP") if (sig := getattr(signal, name, None)) is not None]
    handlers = {sig: signal.signal(sig, _terminate) for sig in signals}
    try:
        full_screen = args.prompt is None and _interactive_terminal()
        if full_screen:
            _load_tui()
        with managed_server() as (port, alias, child, label):
            if args.prompt is None:
                interface = _tui if full_screen else _plain_interactive
                return interface(port, alias, child, label, max_tokens=args.max_tokens)
            return _run_turn(port, alias, child, args.prompt, max_tokens=args.max_tokens)
    except (RavenError, OSError) as error:
        print(_sanitize(f"Error: {error}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
