from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
import ctypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, call, patch

from raven.setup import installer, assets, download
import run
from raven.chat import turn
from raven.chat.session import ConversationSession
from raven import errors, glyphs as terminal_glyphs
from raven.tui import dependencies
from raven.tui import app as tui_app
from raven.tui import render
from raven.tui import plain
from raven import paths
from raven.engine import control, process, profiles, server
from raven.models import registry
from raven.text import _sanitize
from raven.tui import layout, markdown, stream


def _fake_gguf(payload: bytes = b"weights") -> bytes:
    return b"GGUF" + struct.pack("<IQQ", 3, 0, 0) + payload


def _sse_event(choices, *, model="raven-test", **fields) -> bytes:
    chunk = json.dumps({"model": model, "choices": choices, **fields}, ensure_ascii=False)
    return b"data: " + chunk.encode("utf-8") + b"\r\n\r\n"


@contextmanager
def sse_server(serve):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self._handle(body)

        def do_GET(self):
            self._handle(None)

        def _handle(self, body):
            status, payload = serve(body, self.path)
            if payload is None:
                return
            self.send_response(status)
            streaming = not isinstance(payload, bytes)
            self.send_header("Content-Type", "text/event-stream" if streaming else "application/json")
            if not streaming:
                self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            with suppress(BrokenPipeError, ConnectionResetError):
                for part in payload if streaming else (payload,):
                    self.wfile.write(part)
                    self.wfile.flush()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield http.server_port
        finally:
            http.shutdown()
            thread.join()


# Stand-in for `llama-server`. Behavior is driven by `models/control.json`.
_FAKE_SERVER = """#!{python}
import http.server, json, os, signal, sys
from pathlib import Path

args = sys.argv[1:]
port = int(args[args.index("--port") + 1])
alias = args[args.index("--alias") + 1]
control = {{}}
if "-m" in args:
    path = Path(args[args.index("-m") + 1]).parent / "control.json"
    control = json.loads(path.read_text()) if path.exists() else {{}}
if control.get("ignore_term"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if out := control.get("pid_file"):
    Path(out).write_text(str(os.getpid()))
if control.get("exit_early"):
    print("fatal: simulated startup error", file=sys.stderr, flush=True)
    sys.exit(5)
served_alias = control.get("wrong_alias") or alias
slot_processing = bool(control.get("stuck_slot"))

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def do_GET(self):
        if self.path == "/health":
            payload = {{"status": "ok"}}
        elif self.path == "/slots":
            payload = [{{"id": 0, "is_processing": slot_processing}}]
        else:
            payload = {{"data": [{{"id": served_alias}}]}}
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunk = json.dumps({{
            "model": served_alias,
            "choices": [{{"index": 0, "delta": {{"role": "assistant", "content": "OK"}}, "finish_reason": None}}],
        }}).encode()
        final = json.dumps({{
            "model": served_alias,
            "choices": [{{"index": 0, "delta": {{}}, "finish_reason": "stop"}}],
            "usage": {{"prompt_tokens": 10, "completion_tokens": 1}},
            "timings": {{"predicted_per_second": 42.0}},
        }}).encode()
        self.wfile.write(b"data: " + chunk + b"\\r\\n\\r\\n")
        self.wfile.write(b"data: " + final + b"\\r\\n\\r\\n")
        self.wfile.write(b"data: [DONE]\\r\\n\\r\\n")
        self.wfile.flush()

http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _install_fake_runtime(root: Path, script: str) -> Path:
    executable = root / paths._executable_path()
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text(script)
    executable.chmod(0o700)
    models_dir = root / paths._MODELS_DIR
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / assets.MODEL_FILE).write_bytes(_fake_gguf())
    return executable


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class AssetAndLifecycleUnitTests(unittest.TestCase):
    def test_missing_corrupted_multiple_and_escaping_models_match_installer_contract(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        outside = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch("raven.paths._ROOT", root), patch("subprocess.Popen") as popen:
            with self.assertRaisesRegex(errors.RavenError, "llama-server executable is unavailable"):
                with server.managed_server():
                    pass

            _install_fake_runtime(root, "#!/bin/sh\n")
            (root / paths._MODELS_DIR / assets.MODEL_FILE).unlink()

            with self.assertRaisesRegex(errors.RavenError, "Missing GGUF model"):
                with server.managed_server():
                    pass

            (root / paths._MODELS_DIR / "a.gguf").write_bytes(_fake_gguf(b"a"))
            (root / paths._MODELS_DIR / "b.gguf").write_bytes(_fake_gguf(b"b"))
            self.assertEqual([p.name for p in registry.list_models(root)], ["a.gguf", "b.gguf"])
            self.assertEqual(registry.inspect_models(root).name, "a.gguf")
            command, _, label, _ = server._server_command(18081, "raven-test",
                settings=registry.ModelSettings("b.gguf", "auto"))
            self.assertEqual(label, "b")
            self.assertEqual(command[command.index("--reasoning") + 1], "auto")
            self.assertEqual(Path(command[command.index("-m") + 1]).name, "b.gguf")
            (root / paths._MODELS_DIR / "a.gguf").unlink()
            (root / paths._MODELS_DIR / "b.gguf").unlink()

            bad = root / paths._MODELS_DIR / "broken.gguf"
            bad.write_bytes(b"NOT_GGUF")
            with self.assertRaises(errors.RavenError) as err:
                with server.managed_server():
                    pass
            self.assertIn("Invalid or corrupted GGUF", str(err.exception))
            self.assertNotIn("--force", str(err.exception))
            with self.assertRaisesRegex(RuntimeError, "Invalid or corrupted GGUF"):
                registry.validate_gguf(bad)
            bad.unlink()

            escaped = outside / "escape.gguf"
            escaped.write_bytes(_fake_gguf(b"out"))
            (root / paths._MODELS_DIR / "link.gguf").symlink_to(escaped)
            with self.assertRaisesRegex(errors.RavenError, "outside Raven"):
                with server.managed_server():
                    pass
            with self.assertRaisesRegex(RuntimeError, "outside Raven"):
                registry.inspect_models(root)
        popen.assert_not_called()

    def test_server_command_enforces_loopback_hardening_env_strip_and_linux_ld_path(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        _install_fake_runtime(root, "#!/bin/sh\n")
        with (
            patch("raven.paths._ROOT", root),
            patch.dict(os.environ, {"LLAMA_ARG_HOST": "0.0.0.0", "LLAMA_ARG_CTX_SIZE": "99999", "PATH": "/usr/bin"}, clear=True),
            patch("sys.platform", "linux"),
        ):
            command, env, label, _ = server._server_command(18081, "raven-abc")
        self.assertEqual(label, "Qwen3.5-4B-Q4_K_M")
        self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
        self.assertEqual(command[command.index("--port") + 1], "18081")
        self.assertEqual(command[command.index("--alias") + 1], "raven-abc")
        self.assertEqual(command[command.index("--parallel") + 1], "1")
        self.assertEqual(command[command.index("--ctx-size") + 1], "8192")
        for flag in ("--jinja", "--offline", "--no-context-shift", "--no-cache-prompt", "--no-webui"):
            self.assertIn(flag, command)
        self.assertNotIn("LLAMA_ARG_HOST", env)
        self.assertNotIn("LLAMA_ARG_CTX_SIZE", env)
        self.assertEqual(env["LD_LIBRARY_PATH"], str(root / paths._LLAMA_DIR))

    def test_readiness_polling_exited_child_timeout_and_identity_mismatch(self):
        child = Mock()
        child.poll.return_value = 7
        with patch("raven.engine.control._http_get_json") as probe, self.assertRaisesRegex(errors.RavenError, "exited with code 7"):
            control._wait_ready(child, 18081, "raven-abc")
        probe.assert_not_called()

        child.poll.return_value = None
        responses = [
            (503, {"status": "loading"}),
            (200, {"status": "ok"}),
            (200, {"data": [{"id": "raven-abc"}]}),
        ]
        with patch("raven.engine.control._http_get_json", side_effect=responses) as probe, patch("time.sleep"):
            control._wait_ready(child, 18081, "raven-abc")
        self.assertEqual([c.args[1] for c in probe.call_args_list], ["/health", "/health", "/v1/models"])

        bad_responses = [
            (200, {"status": "ok"}),
            (200, {"data": [{"id": "foreign-model"}]}),
        ]
        with patch("raven.engine.control._http_get_json", side_effect=bad_responses), self.assertRaisesRegex(errors.RavenError, "different server"):
            control._wait_ready(child, 18081, "raven-abc")

        with (
            patch("raven.engine.control._STARTUP_SECONDS", 0.05),
            patch("raven.engine.control._http_get_json", side_effect=ConnectionRefusedError),
            patch("time.sleep"),
            self.assertRaisesRegex(errors.RavenError, "did not become ready"),
        ):
            control._wait_ready(child, 18081, "raven-abc")

    def test_shutdown_escalates_on_timeout_and_interrupt(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("llama-server", 4), -9]
        process._stop(child)
        self.assertEqual(child.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=4), call.kill(), call.wait()])

        child2 = Mock()
        child2.poll.return_value = None
        child2.wait.side_effect = [KeyboardInterrupt(), -9]
        with self.assertRaises(KeyboardInterrupt):
            process._stop(child2)
        self.assertEqual(child2.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=4), call.kill(), call.wait()])

    def test_windows_job_object_struct_flags_and_lifecycle_binding(self):
        expected_size = 144 if ctypes.sizeof(ctypes.c_size_t) == 8 else 112
        self.assertEqual(ctypes.sizeof(process._WinExtendedLimit), expected_size)

        observed_flags = []
        kernel32 = Mock()
        kernel32.CreateJobObjectW.return_value = 0x1234

        def check_set_info(job_handle, info_class, info_ptr, info_size):
            self.assertEqual(job_handle, 0x1234)
            self.assertEqual(info_class, 9)
            self.assertEqual(info_size, expected_size)
            struct_obj = ctypes.cast(info_ptr, ctypes.POINTER(process._WinExtendedLimit)).contents
            observed_flags.append(struct_obj.BasicLimitInformation.LimitFlags)
            return 1

        kernel32.SetInformationJobObject.side_effect = check_set_info
        kernel32.AssignProcessToJobObject.return_value = 1
        child = Mock(_handle=0x5678)
        child.poll.return_value = None

        with (
            patch("os.name", "nt"),
            patch.object(process.ctypes, "WinDLL", return_value=kernel32, create=True) as windll_cls,
            patch.object(process.ctypes, "get_last_error", return_value=5, create=True),
        ):
            job = process._attach_windows_job(child)
            self.assertEqual(job, 0x1234)
            windll_cls.assert_called_once_with("kernel32", use_last_error=True)
            self.assertEqual(observed_flags, [0x2000])
            kernel32.AssignProcessToJobObject.assert_called_once_with(0x1234, 0x5678)

            process._close_windows_job(job)
            kernel32.CloseHandle.assert_called_once_with(0x1234)

        with patch("os.name", "nt"):
            self.assertEqual(paths._executable_path().as_posix(), "bin/llama/llama-server.exe")

        # AssignProcessToJobObject failure closes job handle and fails closed.
        kernel32_fail = Mock()
        kernel32_fail.CreateJobObjectW.return_value = 0x2222
        kernel32_fail.SetInformationJobObject.return_value = 1
        kernel32_fail.AssignProcessToJobObject.return_value = 0
        with (
            patch("os.name", "nt"),
            patch.object(process.ctypes, "WinDLL", return_value=kernel32_fail, create=True),
            patch.object(process.ctypes, "get_last_error", return_value=5, create=True),
            self.assertRaisesRegex(errors.RavenError, "Windows Job Object.*error 5"),
        ):
            process._attach_windows_job(child)
        kernel32_fail.CloseHandle.assert_called_once_with(0x2222)

        # Signal setup works without SIGHUP (Windows).
        signal_stub = Mock(spec=["SIGTERM", "signal"])
        signal_stub.SIGTERM = signal.SIGTERM
        signal_stub.signal.side_effect = lambda sig, handler: handler
        child_mock = Mock()
        child_mock.poll.return_value = None
        server_cm = Mock()
        server_cm.__enter__ = Mock(return_value=server.RunningServer((1, "raven-x", child_mock, "M"), profiles.GENERIC))
        server_cm.__exit__ = Mock(return_value=False)
        with (
            patch("raven.app.signal", signal_stub),
            patch("raven.app.managed_server", return_value=server_cm),
            patch("raven.app.prepare"),
            patch("raven.app._runtime_capabilities", return_value=control.ModelCapabilities(context=8192)),
            patch("raven.agent.loop.stream_chat", return_value=turn.Reply("OK", "stop", 5, 1, None)),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(run.main(["Hi"]), 0)
        self.assertEqual(out.getvalue(), "OK\n")


class InferenceTests(unittest.TestCase):
    def test_stream_delivers_before_completion_handles_utf8_and_telemetry(self):
        usage = {"prompt_tokens": 42, "completion_tokens": 4}
        for separate_usage in (False, True):
            with self.subTest(separate_usage=separate_usage):
                received = []
                first_displayed = Event()
                observed = []

                def display(fragment):
                    received.append(fragment)
                    first_displayed.set()

                def chunks():
                    yield b": heartbeat\r\n\r\n"
                    first = _sse_event([{"index": 0, "delta": {"role": "assistant", "content": "Hé"}}],
                                       timings={"predicted_per_second": 999.0})
                    cut = first.index("é".encode("utf-8")) + 1
                    yield first[:cut]
                    yield first[cut:]
                    observed.append(first_displayed.wait(1))
                    yield _sse_event([{"index": 0, "delta": {"content": "llo"}}])
                    final = [{"index": 0, "delta": {}, "finish_reason": "stop"}]
                    if separate_usage:
                        yield _sse_event(final)
                        yield _sse_event([], usage=usage, timings={"predicted_per_second": 47.5})
                    else:
                        yield _sse_event(final, usage=usage)
                    yield b"data: [DONE]\n\n"

                def serve(body, path):
                    observed.append((path, body))
                    return 200, chunks()

                with sse_server(serve) as port:
                    reply = turn.stream_chat(port, "raven-test", "Say hello", on_text=display)

                (path, payload), sent_early = observed
                self.assertEqual(path, "/v1/chat/completions")
                self.assertTrue(sent_early)
                self.assertTrue(payload["stream"])
                self.assertEqual(payload["max_tokens"], 2048)
                self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user"])
                self.assertEqual(payload["messages"][1]["content"], "Say hello")
                self.assertNotIn("tools", payload)
                self.assertEqual(payload["tool_choice"], "none")
                self.assertNotIn("parallel_tool_calls", payload)
                self.assertEqual(received, ["Hé", "llo"])
                self.assertEqual((reply.text, reply.finish), ("Héllo", "stop"))
                self.assertEqual((reply.input_tokens, reply.output_tokens), (42, 4))
                self.assertEqual(reply.decode_tps, 47.5 if separate_usage else None)

    def test_valid_completion_succeeds_when_optional_telemetry_is_missing_or_invalid(self):
        chunks = (
            _sse_event([{"index": 0, "delta": {"content": "Complete answer"}}]),
            _sse_event([{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       usage={"prompt_tokens": "bad", "completion_tokens": -1},
                       timings={"predicted_per_second": "fast"}),
            b"data: [DONE]\n\n",
        )
        with sse_server(lambda *_: (200, chunks)) as port:
            reply = turn.stream_chat(port, "raven-test", "Hello")
        self.assertEqual(reply, turn.Reply("Complete answer", "stop", None, None, None))

        minimal_chunks = (
            _sse_event([{"index": 0, "delta": {"content": "Plain ok"}}]),
            _sse_event([{"index": 0, "delta": {}, "finish_reason": "stop"}]),
            b"data: [DONE]\n\n",
        )
        with sse_server(lambda *_: (200, minimal_chunks)) as port:
            reply = turn.stream_chat(port, "raven-test", "Hello")
        self.assertEqual(reply, turn.Reply("Plain ok", "stop", None, None, None))

    def test_truncation_empty_premature_eof_malformed_and_tool_calls(self):
        prefix = _sse_event([{"delta": {"content": "partial"}}])
        done = b"data: [DONE]\n\n"
        length = _sse_event([{"delta": {}, "finish_reason": "length"}])
        stop = _sse_event([{"delta": {}, "finish_reason": "stop"}])

        with sse_server(lambda *_: (200, (prefix, length, done))) as port:
            reply = turn.stream_chat(port, "raven-test", "Essay", max_tokens=16)
        self.assertEqual((reply.text, reply.finish), ("partial", "length"))

        with sse_server(lambda *_: (200, (stop, done))) as port:
            with self.assertRaisesRegex(errors.RavenError, "without returning any text"):
                turn.stream_chat(port, "raven-test", "Hi")

        # Tool-call and function-call deltas include valid text + finish_reason="stop" so only explicit rejection catches them.
        failure_cases = (
            ("premature_eof", (prefix, stop), "before completion"),
            ("done_without_finish", (prefix, done), "before completion"),
            ("malformed_json", (prefix, b"data: {not-json}\n\n"), "malformed stream JSON"),
            ("wrong_model", (_sse_event([{"delta": {"content": "x"}}], model="other"), stop, done), "model identity"),
            ("tool_delta_with_text", (_sse_event([{"delta": {"content": "hi", "tool_calls": [{"index": 0}]}}]), stop, done), "Unsupported tool-call"),
            ("tool_finish", (prefix, _sse_event([{"delta": {}, "finish_reason": "tool_calls"}]), done), "Unsupported tool-call"),
            ("legacy_fn_with_text", (_sse_event([{"delta": {"content": "hi", "function_call": {"name": "sh"}}}]), stop, done), "Unsupported tool-call"),
            ("provider_error", (b'data: {"error":{"message":"failed"}}\n\n',), "error during generation"),
        )
        for name, parts, pattern in failure_cases:
            with self.subTest(case=name), sse_server(lambda *_, p=parts: (200, p)) as port:
                with self.assertRaisesRegex(errors.RavenError, pattern):
                    turn.stream_chat(port, "raven-test", "Hi")

        with sse_server(lambda *_: (200, b'{"choices":[{"message":{"content":"hi"}}]}')) as port:
            with self.assertRaisesRegex(errors.RavenError, "SSE stream"):
                turn.stream_chat(port, "raven-test", "Hi")

        with sse_server(lambda *_: (400, b'{"error":{"type":"exceed_context_size_error"}}')) as port:
            with self.assertRaisesRegex(errors.RavenError, "context size"):
                turn.stream_chat(port, "raven-test", "Hi")

    def test_prompt_response_limits_timeout_and_worker_exception_propagation(self):
        for bad_prompt in ("", "x" * 16385, "bad\0prompt"):
            with self.subTest(size=len(bad_prompt)), self.assertRaises(errors.RavenError):
                turn.stream_chat(1, "raven-test", bad_prompt)
        for bad_tokens in (0, 4097, True):
            with self.subTest(tokens=bad_tokens), self.assertRaises(errors.RavenError):
                turn.stream_chat(1, "raven-test", "ok", max_tokens=bad_tokens)

        huge = _sse_event([{"delta": {"content": "a" * 70_000}}])
        with sse_server(lambda *_: (200, (huge, huge, _sse_event([{"delta": {}, "finish_reason": "stop"}]), b"data: [DONE]\n\n"))) as port:
            with self.assertRaisesRegex(errors.RavenError, "byte limit"):
                turn.stream_chat(port, "raven-test", "Huge")

        with patch("raven.engine.sse._STREAM_BYTES", 256):
            pad = b": " + b"x" * 150 + b"\r\n\r\n"
            with sse_server(lambda *_: (200, (pad, pad))) as port:
                with self.assertRaisesRegex(errors.RavenError, "stream exceeded the byte limit"):
                    turn.stream_chat(port, "raven-test", "Stream cap")

        # Unexpected exception inside _worker() fails immediately instead of hanging until deadline.
        ok_chunk = _sse_event([{"delta": {"content": "hi"}}])
        with sse_server(lambda *_: (200, (ok_chunk,))) as port:
            t0 = time.monotonic()
            with (
                patch("raven.engine.stream._parse_sse_chunk", side_effect=RuntimeError("boom")),
                self.assertRaisesRegex(errors.RavenError, "Unexpected stream error: boom"),
            ):
                turn.stream_chat(port, "raven-test", "Hi", timeout_seconds=5.0)
            self.assertLess(time.monotonic() - t0, 1.0)

        # Hard wall-clock timeout aborts stalled stream promptly after first delta.
        released = Event()

        def stalled_chunks():
            yield _sse_event([{"delta": {"content": "partial"}}])
            released.wait(3)

        with sse_server(lambda *_: (200, stalled_chunks())) as port:
            displayed = []
            start = time.monotonic()
            try:
                with self.assertRaisesRegex(errors.RavenError, "timed out"):
                    turn.stream_chat(port, "raven-test", "Wait", on_text=displayed.append, timeout_seconds=0.3)
            finally:
                released.set()
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertEqual(displayed, ["partial"])

    def test_delayed_partial_event_survives_receive_poll_intervals(self):
        def chunks():
            event = _sse_event([{"delta": {"content": "partial"}}])
            yield event[:10]
            time.sleep(0.25)
            yield event[10:]
            yield _sse_event([{"delta": {}, "finish_reason": "stop"}])
            yield b"data: [DONE]\n\n"

        with sse_server(lambda *_: (200, chunks())) as port:
            reply = turn.stream_chat(port, "raven-test", "Wait", timeout_seconds=3)
        self.assertEqual((reply.text, reply.finish), ("partial", "stop"))

    def test_external_cancel_event_aborts_stalled_sse(self):
        cancel, released = Event(), Event()
        displayed = []

        def stalled_chunks():
            yield _sse_event([{"delta": {"content": "partial"}}])
            released.wait(3)

        def received(text):
            displayed.append(text)
            cancel.set()

        with sse_server(lambda *_: (200, stalled_chunks())) as port:
            started = time.monotonic()
            try:
                with self.assertRaises(KeyboardInterrupt):
                    turn.stream_chat(port, "raven-test", "Wait", on_text=received, cancel_event=cancel)
            finally:
                released.set()
            self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(displayed, ["partial"])


    def test_cancellation_confirms_idle_or_fails_closed_for_safe_shutdown(self):
        self.assertGreaterEqual(control._CANCEL_CONFIRM_SECONDS, 10.0)

        # Confirm idle succeeds once /slots transitions from processing to idle.
        calls = []

        def serve(_, path):
            calls.append(path)
            if path == "/slots":
                busy = len(calls) < 2
                return 200, json.dumps([{"id": 0, "is_processing": busy}]).encode()
            return 200, b'{"status":"ok"}'

        child = Mock()
        child.poll.return_value = None
        with sse_server(serve) as port:
            control._confirm_idle(port, child, timeout=2.0)
        self.assertGreaterEqual(calls.count("/slots"), 2)

        # Real mid-stream KeyboardInterrupt aborts socket promptly and allows a clean follow-up request.
        released = Event()
        request_count = [0]

        def cancel_then_succeed(body, path):
            request_count[0] += 1
            if request_count[0] == 1:
                def first():
                    yield _sse_event([{"delta": {"content": "first"}}])
                    released.wait(3)
                return 200, first()
            return 200, (
                _sse_event([{"delta": {"content": "second"}}]),
                _sse_event([{"delta": {}, "finish_reason": "stop"}]),
                b"data: [DONE]\n\n",
            )

        with sse_server(cancel_then_succeed) as port:
            def interrupt_on_first(_chunk):
                raise KeyboardInterrupt

            try:
                start = time.monotonic()
                with self.assertRaises(KeyboardInterrupt):
                    turn.stream_chat(port, "raven-test", "First", on_text=interrupt_on_first)
                self.assertLess(time.monotonic() - start, 1.5)
            finally:
                released.set()
            follow_up = turn.stream_chat(port, "raven-test", "Second")
            self.assertEqual((follow_up.text, follow_up.finish), ("second", "stop"))
            self.assertEqual(request_count[0], 2)

        # If a slot remains stuck, _confirm_idle raises RavenError so managed_server shuts down cleanly.
        with sse_server(lambda *_: (200, json.dumps([{"id": 0, "is_processing": True}]).encode())) as port:
            with self.assertRaisesRegex(errors.RavenError, "did not release the cancelled request"):
                control._confirm_idle(port, child, timeout=0.15)


class TerminalInterfaceTests(unittest.TestCase):
    def test_menu_styles_carry_no_background_after_default_ui_merge(self):
        # prompt_toolkit's default UI style paints parent class "menu" with
        # bg:#888888, which renders as white boxes behind every menu row
        # unless our own rules clear it. Only the selected row keeps a
        # highlight bar. Replicate the Application merge.
        try:
            dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))
        from prompt_toolkit.styles import Style, merge_styles
        from prompt_toolkit.styles.defaults import default_ui_style
        merged = merge_styles([default_ui_style(), Style.from_dict(layout._tui_style_dict(False))])
        for cls in ("menu", "menu.cmd", "menu.desc"):
            with self.subTest(cls=cls):
                attrs = merged.get_attrs_for_style_str(f"class:{cls}")
                self.assertIn(attrs.bgcolor, ("", "default"), cls)
                self.assertFalse(attrs.reverse, cls)
        for cls in ("menu.selected", "menu.selected.cmd", "menu.selected.desc"):
            with self.subTest(cls=cls):
                attrs = merged.get_attrs_for_style_str(f"class:{cls}")
                self.assertEqual(attrs.bgcolor, "5b9bd5", cls)
                self.assertFalse(attrs.reverse, cls)
                self.assertFalse(attrs.bold, cls)

    def test_stream_paints_first_text_and_completed_blocks_between_ticks(self):
        ui = Mock(first_visible=None, stream=stream._StreamBlockCommitter(terminal_glyphs._UNICODE_GLYPHS))
        ui.preview_size.return_value = (80, 10)
        feed = tui_app.Terminal.stream_text
        feed(ui, "\n")
        self.assertIsNone(ui.first_visible)
        feed(ui, "First")
        first = ui.first_visible
        self.assertIsNotNone(first)
        feed(ui, " partial")
        feed(ui, " line")
        ui.app._redraw.assert_called_once_with()
        ui.app.invalidate.assert_not_called()
        ui.emit.assert_not_called()
        feed(ui, "\n\nNext")
        ui.emit.assert_called_once()
        self.assertIn("First partial line", "".join(t for _, t in ui.emit.call_args.args[0]))
        self.assertEqual(ui.first_visible, first)

    def test_fixed_input_during_stream_cancel_and_next_turn(self):
        try:
            dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        class Output(DummyOutput):
            def __init__(self):
                self.written = []

            def get_size(self):
                return Size(rows=24, columns=80)

            def write(self, data):
                self.written.append(data)

        output = Output()
        frames, seen, failures, app_flags = [], [], [], []
        ready, streaming, cancelled, recovered = Event(), Event(), Event(), Event()
        child = Mock()
        child.poll.return_value = None

        def observe(app):
            screen = app.renderer.last_rendered_screen
            if screen is None:
                return
            rows = [
                "".join(screen.data_buffer[y][x].char for x in range(80)).rstrip()
                for y in range(screen.height)
            ]
            visible = [r for r in rows if r]
            frames.append(visible)
            ready.set()
            live = "\n".join(visible)
            emitted = "".join(output.written)
            if ("streamed" in live or "streamed" in emitted) and "preview" in live and "Generating" in live:
                streaming.set()
            if "[Cancelled]" in emitted and "Ready" in live:
                cancelled.set()
            if "second answer" in emitted and "Ready" in live:
                recovered.set()

        def app_factory(*args, **kwargs):
            app_flags.append((kwargs.get("full_screen"), kwargs.get("erase_when_done")))
            app = Application(*args, **kwargs)
            app.after_render += observe
            return app

        def fake_stream(port, alias, prompt, *, on_text, cancel_event, **kwargs):
            seen.append(prompt)
            if len(seen) == 1:
                on_text("streamed\n" * 50)
                on_text("preview")
                if not cancel_event.wait(4):
                    raise RuntimeError("Cancellation not received")
                raise KeyboardInterrupt
            on_text("second answer")
            return turn.Reply("second answer", "stop", 12, 4, 42.0)

        with create_pipe_input() as pipe:
            def send():
                try:
                    self.assertTrue(ready.wait(3), "initial render")
                    pipe.send_text("first\r")
                    self.assertTrue(streaming.wait(3), "streaming render")
                    pipe.send_bytes(b"\x03")
                    self.assertTrue(cancelled.wait(3), "cancellation render")
                    pipe.send_text("second\r")
                    self.assertTrue(recovered.wait(3), "recovery render")
                    pipe.send_text("/exit\r")
                except Exception as error:
                    failures.append(error)
                    pipe.send_bytes(b"\x03")
                    time.sleep(0.4)
                    pipe.send_bytes(b"\x03")

            sender = Thread(target=send, daemon=True)
            sender.start()
            with (
                create_app_session(input=pipe, output=output),
                patch("prompt_toolkit.application.Application", side_effect=app_factory),
                patch("raven.agent.loop.stream_chat", side_effect=fake_stream),
                patch("raven.tui.app._confirm_idle") as confirm,
            ):
                code = tui_app._tui(12345, "raven-test", child, "Custom-GGUF", max_tokens=20)
            sender.join(2)

        self.assertFalse(failures, f"TUI errors: {failures}")
        self.assertEqual(code, 0)
        self.assertEqual(seen, ["first", "second"])
        confirm.assert_called_once_with(12345, child)
        self.assertEqual(app_flags, [(False, True)])
        self.assertGreaterEqual(len(frames), 3)
        self.assertTrue(all(any(row.startswith("❯ ") for row in frame) for frame in frames))
        self.assertFalse(any(row.startswith("To Raven ❯ ") for frame in frames for row in frame))
        emitted = "".join(output.written)
        self.assertIn("Custom-GGUF", emitted)
        self.assertIn("Raven", emitted)
        self.assertIn("[Cancelled]", emitted)
        self.assertIn("second answer", emitted)
        self.assertIn("42.0 tok/s", emitted)

    def test_markdown_renderer_tables_code_blocks_citations_and_escape_safety(self):
        try:
            dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))

        md = (
            "# Title\n\n"
            "Use **bold**, *italic*, `code`, 2 * 3, foo_bar_baz, [docs](https://example.com) and [1].\n"
            "Unclosed **streaming bold\n\n"
            "- item one\n"
            "1. ordered one\n"
            "> quoted line\n"
            "---\n\n"
            "| Key | Val |\n"
            "| --- | --- |\n"
            "| A | 1 |\n\n"
            "```python\n"
            "x = 1\t# tab\n"
            "```\n"
            "Escape: \x1b[31mred\x1b[0m"
        )
        lines, in_code, lang = markdown._render_md_blocks(md, 80, terminal_glyphs._UNICODE_GLYPHS, first_marker=True)
        self.assertFalse(in_code)
        self.assertEqual(lang, "")
        flat = layout._join_visual_lines(lines)
        styles_by_text = [(s, t) for s, t in flat]
        plain = "".join(t for _, t in flat)

        self.assertTrue(plain.startswith("Raven › Title"))
        self.assertTrue(any("md.h1" in s and "Title" in t for s, t in styles_by_text))
        self.assertTrue(any("md.bold" in s and "bold" in t for s, t in styles_by_text))
        self.assertTrue(any("md.italic" in s and "italic" in t for s, t in styles_by_text))
        self.assertTrue(any("md.code" in s and "code" in t for s, t in styles_by_text))
        self.assertTrue(any("md.cite" in s and "[1]" in t for s, t in styles_by_text))
        self.assertTrue(any("md.link" in s and "docs" in t for s, t in styles_by_text))
        self.assertIn("2 * 3", plain)
        self.assertIn("foo_bar_baz", plain)
        self.assertIn("**streaming bold", plain)
        self.assertIn("• item one", plain)
        self.assertIn("1. ordered one", plain)
        self.assertIn("╭─ python", plain)
        self.assertIn("│ x = 1   # tab", plain)
        self.assertIn("╰─", plain)
        self.assertIn("┼", plain)
        self.assertIn("\\u{1b}[31mred\\u{1b}[0m", plain)
        self.assertNotIn("\x1b", plain)

        # Offline minimal assistant marker (no Raven label) renders all Markdown blocks cleanly too.
        off_lines, off_in_code, _ = markdown._render_md_blocks(
            md, 80, terminal_glyphs._UNICODE_GLYPHS, first_marker=True, sender=None,
        )
        self.assertFalse(off_in_code)
        off_plain = "".join(t for _, t in layout._join_visual_lines(off_lines))
        self.assertTrue(off_plain.startswith("◆ Title"))
        self.assertNotIn("Raven ›", off_plain)
        self.assertIn("╭─ python", off_plain)

        # Unclosed code fence closes cleanly when requested.
        open_lines, still_open, open_lang = markdown._render_md_blocks("```js\nconst a = 1;", 80, terminal_glyphs._UNICODE_GLYPHS)
        self.assertTrue(still_open)
        self.assertEqual(open_lang, "js")
        closed_lines, still_open2, _ = markdown._render_md_blocks(
            "```js\nconst a = 1;", 80, terminal_glyphs._UNICODE_GLYPHS, close_unclosed_code=True,
        )
        self.assertFalse(still_open2)
        self.assertIn("╰─", "".join(t for _, t in layout._join_visual_lines(closed_lines)))

    def test_stream_block_committer_incremental_flush_and_overflow_safety(self):
        try:
            dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))

        committer = stream._StreamBlockCommitter(terminal_glyphs._UNICODE_GLYPHS)
        # Paragraph not finished yet stays in live preview.
        self.assertEqual(committer.feed("First para", 80, 10), [])
        live = "".join(t for _, t in committer.render_live(80, 10))
        self.assertIn("Raven › First para", live)

        # Blank line triggers incremental commit of completed paragraph.
        committed = committer.feed(" done.\n\nSecond", 80, 10)
        committed_txt = "".join(t for _, t in committed)
        self.assertIn("Raven › First para done.", committed_txt)
        self.assertTrue(committer.started_emitted)
        live2 = "".join(t for _, t in committer.render_live(80, 10))
        self.assertIn("Second", live2)
        self.assertNotIn("Raven ›", live2)

        # Oversized code block overflows safely while keeping fence state across chunks.
        big_code = "\n\n```python\n" + "".join(f"line_{i} = {i}\n" for i in range(20))
        overflow_committed = committer.feed(big_code, 80, 8)
        self.assertTrue(overflow_committed)
        self.assertTrue(committer.in_code)
        overflow_txt = "".join(t for _, t in overflow_committed)
        self.assertIn("╭─ python", overflow_txt)
        self.assertIn("│ line_0 = 0", overflow_txt)

        # Final flush closes any unclosed code fence cleanly.
        tail = "".join(t for _, t in committer.flush(80))
        self.assertIn("line_19 = 19", tail)
        self.assertIn("╰─", tail)
        self.assertFalse(committer.in_code)

        # Offline streaming uses the minimal assistant marker (◆) without a Raven label.
        committer.reset(sender=None)
        self.assertEqual(committer.feed("Offline first", 80, 10), [])
        self.assertIn("◆ Offline first", "".join(t for _, t in committer.render_live(80, 10)))
        off_committed = "".join(t for _, t in committer.feed(" done.\n\nNext", 80, 10))
        self.assertIn("◆ Offline first done.", off_committed)
        self.assertNotIn("Raven ›", off_committed)
        self.assertNotIn("◆", "".join(t for _, t in committer.render_live(80, 10)))

    def test_tui_slash_menu_history_multiline_esc_cancel_copy_and_no_color(self):
        try:
            dependencies._load_tui()
        except errors.RavenError as error:
            self.skipTest(str(error))
        from prompt_toolkit.application import Application, create_app_session
        from prompt_toolkit.data_structures import Size
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        class Output(DummyOutput):
            def __init__(self):
                self.written = []
                self.cleared = 0

            def get_size(self):
                return Size(rows=24, columns=80)

            def write(self, data):
                self.written.append(data)

            def erase_screen(self):
                self.cleared += 1

        output = Output()
        frames, seen, failures = [], [], []
        ready = Event()
        menu_open = Event()
        help_done = Event()
        turn1_done = Event()
        turn2_busy = Event()
        turn2_cancelled = Event()
        copied_notice = Event()
        model_done = Event()
        cleared_evt = Event()
        child = Mock()
        child.poll.return_value = None

        def observe(app):
            screen = app.renderer.last_rendered_screen
            if screen is None:
                return
            rows = [
                "".join(screen.data_buffer[y][x].char for x in range(80)).rstrip()
                for y in range(screen.height)
            ]
            visible = [r for r in rows if r]
            frames.append(visible)
            ready.set()
            live = "\n".join(visible)
            emitted = "".join(output.written)
            if "/help" in live and "/copy" in live and "/model" in live:
                menu_open.set()
            if "Shortcuts" in emitted and "Ready" in live:
                help_done.set()
            if "reply one" in emitted and "Ready" in live:
                turn1_done.set()
            if len(seen) == 2 and "Generating" in live:
                turn2_busy.set()
            if "[Cancelled]" in emitted and "Ready" in live:
                turn2_cancelled.set()
            if "Copied last response" in live:
                copied_notice.set()
            if "Output cap" in emitted and "Ready" in live:
                model_done.set()
            if output.cleared >= 1 and "Ready" in live:
                cleared_evt.set()

        def app_factory(*args, **kwargs):
            app = Application(*args, **kwargs)
            app.after_render += observe
            return app

        def fake_stream(port, alias, prompt, *, on_text, cancel_event, **kwargs):
            seen.append(prompt)
            if len(seen) == 1:
                on_text("reply one")
                return turn.Reply("reply one", "stop", 20, 5, 50.0)
            on_text("working...")
            if not cancel_event.wait(4):
                raise RuntimeError("Esc cancellation not received")
            raise KeyboardInterrupt

        copied_payloads = []

        def fake_copy(text):
            copied_payloads.append(text)
            return True, f"Copied last response ({len(text)} chars) to clipboard."

        with create_pipe_input() as pipe:
            def send():
                try:
                    self.assertTrue(ready.wait(3), "initial render")
                    # Open slash menu and execute highlighted /help via Enter.
                    pipe.send_text("/")
                    self.assertTrue(menu_open.wait(3), "slash menu open")
                    pipe.send_text("\r")
                    self.assertTrue(help_done.wait(3), "/help output")

                    # Draft text, clear with Ctrl+C (does not exit when draft non-empty).
                    pipe.send_text("discard me")
                    time.sleep(0.05)
                    pipe.send_bytes(b"\x03")
                    time.sleep(0.05)

                    # Multiline prompt via Ctrl+J (\n) and backslash continuation.
                    pipe.send_text("line1\nline2\\\rline3\r")
                    self.assertTrue(turn1_done.wait(3), "turn 1 done")

                    # Recall history with Ctrl+P and submit; cancel via Esc.
                    pipe.send_bytes(b"\x10")
                    time.sleep(0.05)
                    pipe.send_text("\r")
                    self.assertTrue(turn2_busy.wait(3), "turn 2 busy")
                    pipe.send_bytes(b"\x1b")
                    self.assertTrue(turn2_cancelled.wait(3), "turn 2 Esc cancel")

                    # /copy copies last successful reply.
                    pipe.send_text("/copy\r")
                    self.assertTrue(copied_notice.wait(3), "/copy notice")

                    # /model prints session stats; /clear clears screen; Ctrl+C on empty exits 130.
                    pipe.send_text("/model\r")
                    self.assertTrue(model_done.wait(3), "/model output")
                    pipe.send_text("/clear\r")
                    self.assertTrue(cleared_evt.wait(3), "/clear screen")
                    pipe.send_bytes(b"\x03")
                except Exception as error:
                    failures.append(error)
                    pipe.send_bytes(b"\x03")
                    time.sleep(0.3)
                    pipe.send_bytes(b"\x03")

            sender = Thread(target=send, daemon=True)
            sender.start()
            with (
                patch.dict(os.environ, {"NO_COLOR": "1"}),
                create_app_session(input=pipe, output=output),
                patch("prompt_toolkit.application.Application", side_effect=app_factory),
                patch("raven.agent.loop.stream_chat", side_effect=fake_stream),
                patch("raven.tui.app._confirm_idle") as confirm,
                patch("raven.tui.app._copy_to_clipboard", side_effect=fake_copy),
            ):
                code = tui_app._tui(12345, "raven-test", child, "Model-X", max_tokens=1024)
            sender.join(2)

        self.assertFalse(failures, f"TUI interaction errors: {failures}")
        self.assertEqual(code, 130)
        self.assertEqual(seen, ["line1\nline2\nline3", "line1\nline2\nline3"])
        self.assertEqual(copied_payloads, ["reply one"])
        self.assertEqual(output.cleared, 1)
        confirm.assert_called_once_with(12345, child)
        # Verify ASCII fallback glyphs and welcome card alignment.
        self.assertEqual(terminal_glyphs._select_glyphs("ascii"), terminal_glyphs._ASCII_GLYPHS)
        ascii_card = "".join(t for _, t in render._format_welcome_card(80, terminal_glyphs._ASCII_GLYPHS))
        self.assertIn("+--", ascii_card)
        self.assertIn("Local inference", ascii_card)
        self.assertNotIn("Model-X", ascii_card)

    def test_welcome_card_is_model_independent_at_wide_and_narrow_widths(self):
        for glyphs in (terminal_glyphs._ASCII_GLYPHS, terminal_glyphs._select_glyphs("utf-8")):
            for width in (20, 40, 59, 60, 80, 100):
                with self.subTest(width=width, glyphs=glyphs):
                    card = "".join(t for _, t in render._format_welcome_card(width, glyphs))
                    self.assertIn("Raven", card)
                    self.assertIn("llama.cpp", card)
                    self.assertNotIn("Qwen", card)
                    self.assertNotIn("MiniCPM", card)
                    self.assertNotIn("Web search", card)


    def test_sanitization_preserves_tab_and_newline_and_escapes_control_chars(self):
        raw = "line1\n\tindented\x1b[2J\x9b31m\x00end"
        self.assertEqual(_sanitize(raw), "line1\n\tindented\\u{1b}[2J\\u{9b}31m\\u{0}end")

    def test_single_prompt_plain_tty_pipe_truncation_and_cancellation(self):
        child = Mock()
        child.poll.return_value = None

        def fake_stream(port, alias, prompt, *, max_tokens, on_text=None, **kwargs):
            text = "**Bold**\n\tcode\x1b[2J"
            if on_text:
                on_text("**Bold**\n")
                on_text("\tcode\x1b[2J")
            return turn.Reply(text, "stop", 15, 6, 51.2)

        with (
            patch("raven.agent.loop.stream_chat", side_effect=fake_stream),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            patch.object(out, "isatty", return_value=True),
        ):
            code = plain._run_turn(12345, "raven-test", child, "Explain")
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(out.getvalue().count("**Bold**"), 1)
        self.assertIn("\tcode\\u{1b}[2J", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())
        self.assertIn("51.2 tok/s | 15 in | 6 out", out.getvalue())

        with (
            patch("raven.agent.loop.stream_chat", side_effect=fake_stream),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            patch.object(out, "isatty", return_value=False),
        ):
            code = plain._run_turn(12345, "raven-test", child, "Explain")
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(out.getvalue(), "**Bold**\n\tcode\\u{1b}[2J\n")

        def trunc_stream(port, alias, prompt, *, on_text=None, **kwargs):
            if on_text:
                on_text("Part 1")
            return turn.Reply("Part 1", "length", 10, 16, None)

        for tty in (True, False):
            with (
                self.subTest(tty=tty),
                patch("raven.agent.loop.stream_chat", side_effect=trunc_stream),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
                patch.object(out, "isatty", return_value=tty),
            ):
                code = plain._run_turn(12345, "raven-test", child, "Long", max_tokens=16)
            self.assertEqual(code, 1)
            self.assertEqual(out.getvalue().count("Part 1"), 1)
            self.assertIn("[Truncated response]", err.getvalue())
            if not tty:
                self.assertEqual(out.getvalue(), "Part 1\n")

        with (
            patch("raven.agent.loop.stream_chat", side_effect=KeyboardInterrupt),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            patch.object(out, "isatty", return_value=False),
        ):
            code = plain._run_turn(12345, "raven-test", child, "Cancel")
        self.assertEqual((code, out.getvalue()), (130, ""))
        self.assertIn("Cancelled.", err.getvalue())

    def test_interactive_context_reset_abort_confirmation_and_cli_rejection(self):
        child = Mock()
        child.poll.return_value = None

        seen_prompts = []
        seen_contexts = []
        outcomes = iter([
            turn.Reply("Hello Alex", "stop", 12, 3, None),
            KeyboardInterrupt(),
            errors.RavenError("The request timed out"),
            turn.Reply("Alex", "stop", 10, 2, None),
            turn.Reply("No memory", "stop", 10, 2, None),
        ])

        def fake_stream(port, alias, prompt, *, on_text=None, context, **kwargs):
            seen_prompts.append(prompt)
            seen_contexts.append(tuple(t.user for t in context.turns))
            item = next(outcomes)
            if isinstance(item, BaseException):
                if on_text:
                    on_text("draft")
                raise item
            if on_text:
                on_text(item.text)
            return item

        inputs = ["My name is Alex.", "   ", "Cancel me", "Timeout me", "What is my name?",
                  "/status", "/reset", "What is my name?", "/help", "/exit"]
        with (
            patch("builtins.input", side_effect=inputs),
            patch("raven.agent.loop.stream_chat", side_effect=fake_stream),
            patch("raven.tui.plain._confirm_idle") as confirm_idle,
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            patch.object(out, "isatty", return_value=True),
        ):
            code = plain._plain_interactive(12345, "raven-test", child, "Qwen3.5-4B-Q4_K_M")
        self.assertEqual(code, 0)
        self.assertEqual(seen_prompts, ["My name is Alex.", "Cancel me", "Timeout me",
                                        "What is my name?", "What is my name?"])
        self.assertEqual(seen_contexts, [(), ("My name is Alex.",), ("My name is Alex.",),
                                         ("My name is Alex.",), ()])
        self.assertIn("Conversation reset.", out.getvalue())
        self.assertIn("2 stored turns", out.getvalue())
        # Both cancellation and timeout confirm slot idle before resuming prompt.
        self.assertEqual(confirm_idle.call_count, 2)
        self.assertIn("Hello Alex", out.getvalue())
        self.assertIn("No memory", out.getvalue())
        self.assertIn("/quit or /exit", out.getvalue())
        self.assertIn("[Incomplete response]", err.getvalue())
        self.assertIn("Cancelled.", err.getvalue())

        # Interactive loop exits 1 if managed child dies mid-turn.
        dead_child = Mock()
        dead_child.poll.return_value = 1
        with (
            patch("builtins.input", side_effect=["Hi"]),
            patch("raven.agent.loop.stream_chat", side_effect=errors.RavenError("server exited")),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(plain._plain_interactive(12345, "raven-test", dead_child, "Model"), 1)

        # Ctrl-C while the next prompt prefix is being prepared: the reply was already
        # printed and committed, so the turn stands and Raven returns to the prompt.
        manager = Mock()
        manager.session = ConversationSession()
        manager.runtime_identity = "test-runtime"
        manager.context_model_id = "test"
        manager.starting = False
        manager.startup_status.return_value = ""
        manager.runtime = (12345, "raven-test", child, "Model")
        manager.running_settings.reasoning = "off"
        manager.session.bind_runtime("test-runtime", "test", 8192, port=12345, alias="raven-test")
        manager.begin_foreground.return_value.cancel_event = Event()
        manager.publish_foreground.side_effect = lambda lease, action: action()
        manager.capabilities.context = None
        manager.profile.turn_seconds = 60
        manager.profile.prompt_reuse = True
        manager.speculative_status.return_value = "DFlash active"
        manager.take_notice.return_value = "Launch notice."  # loading finished before the first message
        manager.status_lines.return_value = [("Runtime", "llama.cpp b13368"), ("Decoding", "conventional")]
        manager.prepare.side_effect = KeyboardInterrupt
        # This mock represents the owner invoking an accepted publication callback.
        manager.finish_foreground.side_effect = lambda lease, publication=None: publication() if publication else None
        with (
            patch("builtins.input", side_effect=["Hi", "/status", "/exit"]),
            patch("raven.agent.loop.stream_chat",
                  return_value=turn.Reply("Hello.", "stop", 5, 2, None, (5, 0, 0))),
            patch("raven.tui.plain.performance"),
            patch("raven.chat.compaction_runtime._count_context_tokens", autospec=True, return_value=10),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(plain._plain_interactive(12345, "raven-test", child, "Model", manager=manager), 0)
        manager.prepare.assert_called_once()
        manager.take_notice.assert_called_once()
        self.assertLess(out.getvalue().index("Launch notice."), out.getvalue().index("Hello."))
        self.assertIn("1 stored turns", out.getvalue())
        self.assertIn("Speculative: DFlash active", out.getvalue())  # plain /status matches the TUI
        self.assertIn("Runtime     llama.cpp b13368", out.getvalue())  # what actually serves

        for inputs_case in (["/quit"], [EOFError()]):
            with patch("builtins.input", side_effect=inputs_case), redirect_stdout(io.StringIO()):
                self.assertEqual(plain._plain_interactive(12345, "raven-test", child, "Model"), 0)

        with patch.object(sys, "version_info", (3, 11, 9)), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(run.main([]), 1)
        self.assertIn("Python 3.12", err.getvalue())

        for bad_argv in (
            ["--max-tokens", "0", "Hi"],
            ["--max-tokens", "4097", "Hi"],
            ["--endpoint", "http://127.0.0.1:8081/v1/chat/completions", "Hi"],
            ["--model", "qwen", "Hi"],
        ):
            with self.subTest(bad_argv=bad_argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
                run.main(bad_argv)
            self.assertEqual(ex.exception.code, 2)


class SubprocessLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.server = _install_fake_runtime(self.root, _FAKE_SERVER.format(python=sys.executable))
        self.repo_root = str(Path(__file__).resolve().parent.parent)
        self._cleanup_pids: list[int] = []
        self._cleanup_procs: list[subprocess.Popen] = []

    def tearDown(self):
        for proc in self._cleanup_procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    pipe.close()
        for pid in self._cleanup_pids:
            with suppress(OSError):
                os.kill(pid, signal.SIGKILL)

    def _control(self, **options) -> None:
        (self.root / paths._MODELS_DIR / "control.json").write_text(json.dumps(options))

    def _spawn_runner(self, body: str) -> subprocess.Popen:
        code = (
            f"import signal, sys\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {self.repo_root!r})\n"
            f"from raven import paths\nfrom raven.engine import server\nfrom raven.chat import turn\n"
            f"paths._ROOT = Path({str(self.root)!r})\n"
            f"def _term(s, _f): raise SystemExit(128 + s)\n"
            f"signal.signal(signal.SIGTERM, _term)\n"
            f"signal.signal(signal.SIGHUP, _term)\n"
            f"{body}"
        )
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._cleanup_procs.append(proc)
        return proc

    def _wait_dead(self, pid: int, timeout: float = 3.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not _alive(pid):
                return True
            time.sleep(0.02)
        return not _alive(pid)

    def _expect_line(self, proc: subprocess.Popen, expected: str) -> None:
        line = proc.stdout.readline().strip()
        if line != expected:
            self.fail(f"Expected {expected!r}, got {line!r}; stderr={proc.stderr.read()!r}")

    def test_normal_exit_eof_sigterm_sighup_startup_failures_and_stuck_cancel_shutdown(self):
        for mode in ("normal", "eof", "sigterm", "sighup"):
            pid_file = self.root / f"{mode}.pid"
            if mode == "normal":
                body = (
                    "with server.managed_server() as running:\n"
                    "    port, alias, child, _ = running.connection\n"
                    "    r = turn.stream_chat(port, alias, 'Say OK')\n"
                    "    assert r.text == 'OK'\n"
                    "    print('READY', flush=True)\n"
                )
            elif mode == "eof":
                body = (
                    "with server.managed_server():\n"
                    "    print('READY', flush=True)\n"
                    "    sys.stdin.read()\n"
                )
            else:
                body = (
                    "import time\n"
                    "with server.managed_server():\n"
                    "    print('READY', flush=True)\n"
                    "    time.sleep(30)\n"
                )
            self._control(pid_file=str(pid_file))
            proc = self._spawn_runner(body)
            self._expect_line(proc, "READY")
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            if mode == "eof":
                proc.stdin.close()
            elif mode == "sigterm":
                proc.send_signal(signal.SIGTERM)
            elif mode == "sighup":
                proc.send_signal(signal.SIGHUP)
            proc.wait(timeout=5)
            with self.subTest(mode=mode):
                self.assertTrue(self._wait_dead(child_pid))

        with patch.object(paths, "_ROOT", self.root), redirect_stderr(io.StringIO()):
            # Early startup crash surfaces server log tail.
            self._control(exit_early=True)
            with self.assertRaisesRegex(errors.RavenError, "simulated startup error"):
                with server.managed_server():
                    pass

            # Wrong alias fails closed and cleans up child.
            pid_file = self.root / "bad_alias.pid"
            self._control(wrong_alias="wrong-model", pid_file=str(pid_file))
            with self.assertRaisesRegex(errors.RavenError, "different server"):
                with server.managed_server():
                    pass
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))

            # Child ignoring SIGTERM is escalated to SIGKILL and leaves no orphan.
            pid_file = self.root / "ignore_term.pid"
            self._control(ignore_term=True, pid_file=str(pid_file))
            with patch.object(process, "_STOP_SECONDS", 0.2):
                with server.managed_server() as running:
                    port, alias, _, _ = running.connection
                    reply = turn.stream_chat(port, alias, "Hi")
                    self.assertEqual(reply.text, "OK")
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))

            # Startup KeyboardInterrupt cleans up spawned child.
            pid_file = self.root / "cancel_start.pid"

            def cancel_after_spawn(child, _port, _alias, **_kwargs):
                end = time.monotonic() + 2.0
                while not pid_file.exists() and time.monotonic() < end:
                    time.sleep(0.01)
                raise KeyboardInterrupt

            self._control(pid_file=str(pid_file))
            with patch.object(server, "_wait_ready", side_effect=cancel_after_spawn):
                with self.assertRaises(KeyboardInterrupt):
                    with server.managed_server():
                        pass
                child_pid = int(pid_file.read_text())
                self._cleanup_pids.append(child_pid)
                self.assertTrue(self._wait_dead(child_pid))

            # Failed cancellation confirmation safely terminates child and exits 1 (no hot-restart).
            pid_file = self.root / "stuck_cancel.pid"
            self._control(stuck_slot=True, pid_file=str(pid_file))
            with (
                patch.object(control, "_CANCEL_CONFIRM_SECONDS", 0.15),
                patch("raven.app.prepare"),  # the fixture's tiny Default stands in for verified weights
                patch("builtins.input", side_effect=["Long prompt"]),
                patch("raven.agent.loop.stream_chat", side_effect=KeyboardInterrupt),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()) as err,
            ):
                rc = run.main([])
            self.assertEqual(rc, 1)
            self.assertIn("did not release the cancelled request", err.getvalue())
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))

    def test_concurrent_session_posix_orphan_and_install_lock_protection(self):
        pid_file = self.root / "active.pid"
        body = (
            "import time\n"
            "with server.managed_server():\n"
            "    print('READY', flush=True)\n"
            "    time.sleep(30)\n"
        )
        self._control(pid_file=str(pid_file))
        p1 = self._spawn_runner(body)
        self._expect_line(p1, "READY")
        active_pid = int(pid_file.read_text())
        self._cleanup_pids.append(active_pid)
        try:
            with patch.object(paths, "_ROOT", self.root), self.assertRaisesRegex(errors.RavenError, "already running"):
                with server.managed_server():
                    pass
            self.assertTrue(_alive(active_pid))

            with (
                patch.object(download._OPENER, "open", side_effect=AssertionError("unexpected network call")),
                self.assertRaisesRegex(RuntimeError, "currently running"),
            ):
                installer.install(self.root, system="Darwin", machine="arm64")
            self.assertTrue(_alive(active_pid))

            os.kill(p1.pid, signal.SIGKILL)
            p1.wait(timeout=5)
            with patch.object(paths, "_ROOT", self.root), self.assertRaisesRegex(errors.RavenError, "already running"):
                with server.managed_server():
                    pass
        finally:
            os.kill(active_pid, signal.SIGKILL)
            self.assertTrue(self._wait_dead(active_pid))


if __name__ == "__main__":
    unittest.main()
