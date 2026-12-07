from contextlib import redirect_stderr, redirect_stdout, suppress
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, call, patch

from raven import launcher
from raven.__main__ import _TerminalMarkdown, _interactive, main
from raven.contracts import RavenError
from raven.model import Reply


class LauncherTests(unittest.TestCase):
    def test_readiness_waits_for_the_launched_model(self):
        child = Mock()
        child.poll.return_value = None
        model = Mock()
        model.verify.side_effect = [RavenError("unavailable", "loading"), None]
        with patch("raven.launcher.time.sleep"):
            launcher._wait_ready(child, model)
        self.assertEqual(model.verify.call_args_list, [call(0.5, require_health=True)] * 2)

    def test_exited_child_prevents_endpoint_admission(self):
        child = Mock()
        child.poll.return_value = 7
        model = Mock()
        with self.assertRaisesRegex(RavenError, "exited with code 7"):
            launcher._wait_ready(child, model)
        model.verify.assert_not_called()

    def test_shutdown_escalates_if_the_launched_process_does_not_exit(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("llama-server", 4), -9]

        launcher._stop(child)

        self.assertEqual(child.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=4),
                                           call.kill(), call.wait()])

    def test_readiness_fails_closed_on_wrong_identity(self):
        child = Mock()
        child.poll.return_value = None
        model = Mock()
        model.verify.side_effect = RavenError("model_mismatch", "different server")
        with self.assertRaisesRegex(RavenError, "different server"):
            launcher._wait_ready(child, model)
        model.verify.assert_called_once()

    def test_missing_or_ambiguous_llama_assets_fail_clearly_without_fallback(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        outside = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch("raven.launcher._ROOT", root), patch("raven.launcher.subprocess.Popen") as popen:
            with self.assertRaisesRegex(RavenError, "llama-server executable is unavailable"):
                with launcher.managed():
                    pass
            _install_llama(root, "#!/bin/sh\n")
            (root / launcher._MODELS_DIR / "Qwen3.5-4B-Q4_K_M.gguf").unlink()
            with self.assertRaisesRegex(RavenError, "Missing GGUF model"):
                with launcher.managed():
                    pass
            (root / launcher._MODELS_DIR / "a.gguf").write_text("fixture")
            (root / launcher._MODELS_DIR / "b.gguf").write_text("fixture")
            with self.assertRaisesRegex(RavenError, "Multiple GGUF files"):
                with launcher.managed():
                    pass
            (root / launcher._MODELS_DIR / "a.gguf").unlink()
            (root / launcher._MODELS_DIR / "b.gguf").unlink()
            escaped = outside / "escape.gguf"
            escaped.write_text("fixture")
            (root / launcher._MODELS_DIR / "link.gguf").symlink_to(escaped)
            with self.assertRaisesRegex(RavenError, "outside Raven"):
                with launcher.managed():
                    pass
        popen.assert_not_called()

    def test_configuration_strips_llama_env_and_sets_linux_library_path(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        _install_llama(root, "#!/bin/sh\n")
        with (patch("raven.launcher._ROOT", root),
              patch.dict(os.environ, {"LLAMA_ARG_CTX_SIZE": "99999", "PATH": "/usr/bin"}, clear=True),
              patch("raven.launcher.sys.platform", "linux")):
            command, env, label = launcher._configuration(18081, "raven-abc")
        self.assertEqual(label, "Qwen3.5-4B-Q4_K_M")
        self.assertIn("--alias", command)
        self.assertIn("raven-abc", command)
        self.assertIn("--offline", command)
        self.assertNotIn("LLAMA_ARG_CTX_SIZE", env)
        self.assertEqual(env["LD_LIBRARY_PATH"], str(root / launcher._LLAMA_DIR))

    def test_windows_paths_ansi_guard_and_signal_setup_work_without_sighup(self):
        from raven import __main__ as raven_main

        with patch("raven.launcher.os.name", "nt"):
            self.assertEqual(launcher._executable_path().as_posix(), "bin/llama/llama-server.exe")
        with patch("raven.__main__.os.name", "nt"), patch.dict(os.environ, {}, clear=True):
            self.assertFalse(raven_main._supports_ansi(True))
        with patch("raven.__main__.os.name", "nt"), patch.dict(os.environ, {"WT_SESSION": "1"}, clear=True):
            self.assertTrue(raven_main._supports_ansi(True))

        model = Mock(model="qwen")
        model.complete.return_value = Reply("OK", "stop", 1, 5)
        signal_stub = Mock(spec=["SIGTERM", "signal"])
        signal_stub.SIGTERM = signal.SIGTERM
        signal_stub.signal.side_effect = lambda sig, handler: handler
        with (patch("raven.__main__.signal", signal_stub),
              patch("raven.__main__.LocalModel", return_value=model),
              redirect_stdout(io.StringIO()) as out):
            status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "qwen", "Hi"])
        self.assertEqual((status, out.getvalue()), (0, "OK\n"))

    def test_external_selection_never_starts_or_stops_a_managed_child(self):
        model = Mock(model="qwen")
        model.complete.return_value = Reply("Hello", "stop", 1, 8)
        with (patch("raven.__main__.LocalModel", return_value=model),
              patch("raven.__main__.managed") as managed, redirect_stdout(io.StringIO()) as out):
            status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                           "--model", "qwen", "Hello"])
        self.assertEqual((status, out.getvalue()), (0, "Hello\n"))
        model.verify.assert_called_once()
        managed.assert_not_called()

    def test_default_launch_reuses_discovered_loopback_server_or_falls_back_to_managed(self):
        discovered = Mock(model="qwen4")
        discovered.complete.return_value = Reply("From active server", "stop", 3, 10)
        with (patch("raven.__main__.LocalModel.discover", return_value=discovered),
              patch("raven.__main__.managed") as managed, redirect_stdout(io.StringIO()) as out):
            status = main(["Hello"])
        self.assertEqual((status, out.getvalue()), (0, "From active server\n"))
        managed.assert_not_called()

        fallback = Mock(model="qwen3.5-4b")
        fallback.complete.return_value = Reply("From managed", "stop", 2, 10)
        managed_cm = Mock()
        managed_cm.__enter__ = Mock(return_value=(fallback, "Qwen3.5-4B-Q4_K_M", "llama.cpp"))
        managed_cm.__exit__ = Mock(return_value=False)
        with (patch("raven.__main__.LocalModel.discover", return_value=None),
              patch("raven.__main__.managed", return_value=managed_cm) as managed, redirect_stdout(io.StringIO()) as out):
            status = main(["Hello"])
        self.assertEqual((status, out.getvalue()), (0, "From managed\n"))
        managed.assert_called_once()

        with (patch("raven.__main__.LocalModel.discover",
                    side_effect=RavenError("unavailable", "The local model server is loading or busy")),
              patch("raven.__main__.managed") as managed, redirect_stderr(io.StringIO()) as err):
            status = main(["Hello"])
        self.assertEqual(status, 1)
        self.assertIn("unavailable -", err.getvalue())
        managed.assert_not_called()

    def test_single_prompt_streams_on_a_terminal_with_session_identity(self):
        model = Mock(model="actual-model")

        def complete(messages, *, on_text, **options):
            self.assertNotIn("tools", options)
            self.assertEqual(messages[-1], {"role": "user", "content": "Introduce yourself"})
            metadata = messages[0]["content"].split("\nSession: ")[1]
            self.assertEqual(json.loads(metadata), {"model": "actual-model", "engine": "unknown"})
            on_text("Hello ")
            self.assertEqual(out.getvalue(), "Hello ")
            on_text("friend\x9b2J")
            return Reply("Hello friend\x9b2J", "stop", 2, 24, decode_tps=48.25)

        model.complete.side_effect = complete
        with (patch("raven.__main__.LocalModel", return_value=model), redirect_stdout(io.StringIO()) as out,
              patch.object(out, "isatty", return_value=True)):
            status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                           "--model", "actual-model", "Introduce yourself"])
        self.assertEqual(status, 0)
        self.assertEqual(out.getvalue().count(r"Hello friend\u{9b}2J"), 1)
        self.assertIn("48.2 tok/s · 24 in · 2 out", out.getvalue())
        model.complete.assert_called_once()

    def test_terminal_formats_fragmented_markdown_without_buffering_prose(self):
        model = Mock(model="actual-model")
        fragments = ("Ringkasan dulu. ", "*", "*Penting", "**.\n## Ti", "ndakan\n- Gu",
                     "nakan `ra", "ven`.\n``", "`py\nprint('**literal**')\n```\n", "Akhir\x1b[2J *")

        def complete(messages, *, on_text, **options):
            on_text(fragments[0])
            self.assertEqual(out.getvalue(), fragments[0])
            for fragment in fragments[1:]:
                on_text(fragment)
            self.assertIn("\x1b[1mPenting\x1b[0m.", out.getvalue())
            return Reply("".join(fragments), "stop", 12, 27)

        model.complete.side_effect = complete
        with (patch("raven.__main__.LocalModel", return_value=model), redirect_stdout(io.StringIO()) as out,
              patch.object(out, "isatty", return_value=True), patch.dict(os.environ, {"TERM": "xterm"}, clear=True)):
            status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model", "Help"])
        self.assertEqual(status, 0)
        plain = re.sub(r"\x1b\[[0-9]+m", "", out.getvalue())
        self.assertTrue(plain.startswith("Ringkasan dulu. Penting.\nTindakan\n• Gunakan raven.\n"
                                         "print('**literal**')\nAkhir\\u{1b}[2J *\n\n"))

    def test_terminal_markdown_keeps_long_or_unmatched_markers_literal(self):
        source = "**" + "x" * 200 + "\n2**3 and **unclosed"
        for step in (1, len(source)):
            renderer = _TerminalMarkdown()
            text = "".join(renderer.feed(source[start:start + step]) for start in range(0, len(source), step))
            self.assertTrue(text.startswith("**" + "x" * 200 + "\n2**3 and "))
            self.assertEqual(text + renderer.feed("", finish=True), source + "\n")

    def test_terminal_and_pipe_can_keep_literal_markdown(self):
        model = Mock(model="actual-model")

        def complete(messages, on_text=None, **options):
            if on_text:
                on_text("**Literal**")
            return Reply("**Literal**", "stop", 1, 8)

        model.complete.side_effect = complete
        for tty, env in ((True, {"TERM": "xterm", "NO_COLOR": "1"}), (True, {"TERM": "dumb"}),
                         (False, {"TERM": "xterm"})):
            with (self.subTest(tty=tty, env=env), patch("raven.__main__.LocalModel", return_value=model),
                  redirect_stdout(io.StringIO()) as out, patch.object(out, "isatty", return_value=tty),
                  patch.dict(os.environ, env, clear=True)):
                status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model", "Help"])
                self.assertEqual(status, 0)
                self.assertTrue(out.getvalue().startswith("**Literal**\n"))
                self.assertNotIn("\x1b", out.getvalue())
                if not tty:
                    self.assertEqual(out.getvalue(), "**Literal**\n")

    def test_interactive_is_stateless_and_handles_truncation_and_cancellation(self):
        model = Mock()
        responses = iter([
            Reply("Hello Alex\x1b[2J", "stop", 8, 17),
            Reply("short", "length", 20, 35),
            KeyboardInterrupt(),
            Reply("I do not know", "stop", 4, 24, 16),
        ])

        def complete(messages, *, on_text, **options):
            response = next(responses)
            if isinstance(response, KeyboardInterrupt):
                on_text("cancelled draft")
                raise response
            on_text(response.text[:1])
            on_text(response.text[1:])
            return response

        model.complete.side_effect = complete
        prompts = ["My name is Alex.", "Not completed.", "Cancelled.", "My name?", "/help", "/exit"]
        with (patch("builtins.input", side_effect=prompts), redirect_stdout(io.StringIO()) as out,
              redirect_stderr(io.StringIO()) as err, patch("raven.__main__.sys.stdin", Mock(isatty=Mock(return_value=True))),
              patch.object(out, "isatty", return_value=True)):
            self.assertEqual(_interactive(model, "Qwen", "llama.cpp"), 0)
        self.assertEqual(out.getvalue().count("Hello Alex\\u{1b}[2J"), 1)
        self.assertIn("16 cached", out.getvalue())
        self.assertIn("short", out.getvalue())
        self.assertIn("/quit or /exit", out.getvalue())
        self.assertNotIn("/reset", out.getvalue())
        self.assertNotIn("GitHub", out.getvalue())
        self.assertEqual(err.getvalue().count("[Truncated response]"), 1)
        self.assertEqual(err.getvalue().count("[Incomplete response]"), 1)
        self.assertIn("cancelled", err.getvalue())
        calls = [item.args[0] for item in model.complete.call_args_list]
        self.assertEqual(len(calls), 4)
        for messages, prompt in zip(calls, prompts[:4]):
            self.assertEqual([msg["role"] for msg in messages], ["system", "user"])
            self.assertEqual(messages[1]["content"], prompt)
        self.assertTrue(all(messages[0] == calls[0][0] for messages in calls))

    def test_chat_output_limits_and_truncation_across_streaming_buffered_and_pipe(self):
        # Default ordinary chat gets 2048 max_tokens; --max-tokens overrides it
        observed_max = []
        model = Mock(model="actual-model")

        def ok_complete(messages, *, max_tokens, on_text=None, **options):
            observed_max.append(max_tokens)
            text = "Short answer." if max_tokens < 100 else "Long complete essay " * 40
            if on_text:
                on_text(text)
            return Reply(text, "stop", min(max_tokens, 600), 20)

        model.complete.side_effect = ok_complete
        for argv, tty, expected_max in (
            (["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model", "Write long"], False, 2048),
            (["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model", "--max-tokens", "64", "Hi"], True, 64),
        ):
            with (patch("raven.__main__.LocalModel", return_value=model), redirect_stdout(io.StringIO()) as out,
                  redirect_stderr(io.StringIO()) as err, patch.object(out, "isatty", return_value=tty)):
                self.assertEqual(main(argv), 0)
            self.assertEqual(observed_max[-1], expected_max)
            self.assertEqual(err.getvalue(), "")
            self.assertTrue(out.getvalue().strip())

        # Truncation on streaming TTY, buffered TTY (non-SSE JSON), and pipe preserves safe text and exits 1
        for mode, tty, stream_chunks in (("tty-stream", True, True), ("tty-buffered", True, False), ("pipe", False, False)):
            def trunc_complete(messages, *, max_tokens, on_text=None, stream_chunks=stream_chunks, **options):
                if on_text and stream_chunks:
                    on_text("Part 1 ")
                    on_text("**cut")
                return Reply("Part 1 **cut", "length", max_tokens, 20)

            model.complete.side_effect = trunc_complete
            with (self.subTest(mode=mode), patch("raven.__main__.LocalModel", return_value=model),
                  redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err,
                  patch.object(out, "isatty", return_value=tty), patch.dict(os.environ, {"TERM": "xterm"}, clear=True)):
                status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model",
                               "--max-tokens", "32", "Write an essay"])
            self.assertEqual(status, 1)
            self.assertIn("Part 1 **cut", out.getvalue())
            if tty:
                self.assertIn("[Truncated response]", err.getvalue())
                self.assertIn("32 out", out.getvalue())
            else:
                self.assertEqual(out.getvalue(), "Part 1 **cut\n")
                self.assertIn("truncated -", err.getvalue())

        # Cancellation on pipe exits 130 with empty stdout
        model.complete.side_effect = KeyboardInterrupt()
        with (patch("raven.__main__.LocalModel", return_value=model), redirect_stdout(io.StringIO()) as out,
              redirect_stderr(io.StringIO()) as err, patch.object(out, "isatty", return_value=False)):
            status = main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions", "--model", "actual-model", "Cancel"])
        self.assertEqual((status, out.getvalue()), (130, ""))
        self.assertIn("cancelled", err.getvalue())

        # Invalid limits, incomplete endpoint pairs and retired options are rejected at admission
        for bad_argv in (["--max-tokens", "0", "Hi"], ["--max-tokens", "4097", "Hi"],
                         ["--endpoint", "http://127.0.0.1:8081/v1/chat/completions"], ["--model", "example"],
                         ["--request", "-"], ["--cache"], ["--no-memory"],
                         ["--github-owner", "example"], ["--github-repo", "owner/repo"], ["--github-create", "example"]):
            with self.subTest(bad_argv=bad_argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
                main(bad_argv)
            self.assertEqual(ex.exception.code, 2)


# A stand-in for `llama-server`. Per-test behavior comes from a control file beside the GGUF model.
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
    sys.exit(5)
served_alias = control.get("wrong_alias") or alias

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def do_GET(self):
        if self.path == "/health":
            payload = {{"status": "ok"}}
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
        payload = {{
            "model": served_alias,
            "choices": [{{"message": {{"content": "OK"}}, "finish_reason": "stop"}}],
            "usage": {{"prompt_tokens": 10, "completion_tokens": 1}},
        }}
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _install_llama(root: Path, script: str) -> Path:
    executable = root / launcher._executable_path()
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text(script)
    executable.chmod(0o700)
    models_dir = root / launcher._MODELS_DIR
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "Qwen3.5-4B-Q4_K_M.gguf").write_text("fixture")
    return executable


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.server = _install_llama(self.root, _FAKE_SERVER.format(python=sys.executable))
        self.repo_root = str(Path(__file__).resolve().parent.parent)
        self._cleanup_pids = []
        self._cleanup_procs = []

    def tearDown(self):
        for proc in self._cleanup_procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
        for pid in self._cleanup_pids:
            with suppress(OSError):
                os.kill(pid, signal.SIGKILL)

    def _control(self, **options) -> None:
        (self.root / launcher._MODELS_DIR / "control.json").write_text(json.dumps(options))

    def _spawn_raven(self, body: str) -> subprocess.Popen:
        code = (
            f"import signal, sys\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {self.repo_root!r})\n"
            f"from raven import launcher\n"
            f"launcher._ROOT = Path({str(self.root)!r})\n"
            f"def _term(s, _f): raise SystemExit(128 + s)\n"
            f"signal.signal(signal.SIGTERM, _term)\n"
            f"signal.signal(signal.SIGHUP, _term)\n"
            f"{body}"
        )
        proc = subprocess.Popen([sys.executable, "-B", "-c", code], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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

    def test_normal_exit_eof_sigterm_sighup_and_startup_failures_leave_no_child(self):
        # Normal context exit, EOF, SIGTERM, and SIGHUP all shut down the managed child cleanly
        for mode in ("normal", "eof", "sigterm", "sighup"):
            pid_file = self.root / f"{mode}.pid"
            if mode == "normal":
                body = ("with launcher.managed():\n"
                        "    print('READY', flush=True)\n")
            elif mode == "eof":
                body = ("with launcher.managed():\n"
                        "    print('READY', flush=True)\n"
                        "    sys.stdin.read()\n")
            else:
                body = ("import time\n"
                        "with launcher.managed():\n"
                        "    print('READY', flush=True)\n"
                        "    time.sleep(30)\n")
            self._control(pid_file=str(pid_file))
            proc = self._spawn_raven(body)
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

        # Startup exit failure, readiness mismatch, and KeyboardInterrupt during startup leave no child
        with patch.object(launcher, "_ROOT", self.root):
            self._control(exit_early=True)
            with self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "runtime")

            pid_file = self.root / "bad_alias.pid"
            self._control(wrong_alias="wrong-model", pid_file=str(pid_file))
            with self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "model_mismatch")
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))

            pid_file = self.root / "cancel_start.pid"

            def cancel_after_spawn(child, _model):
                end = time.monotonic() + 2.0
                while not pid_file.exists() and time.monotonic() < end:
                    time.sleep(0.01)
                raise KeyboardInterrupt

            self._control(pid_file=str(pid_file))
            with patch.object(launcher, "_wait_ready", side_effect=cancel_after_spawn):
                with self.assertRaises(KeyboardInterrupt):
                    with launcher.managed():
                        pass
                child_pid = int(pid_file.read_text())
                self._cleanup_pids.append(child_pid)
                self.assertTrue(self._wait_dead(child_pid))

            # Cancellation during active inference also shuts down the child cleanly
            pid_file = self.root / "cancel_infer.pid"
            self._control(pid_file=str(pid_file))
            with self.assertRaises(KeyboardInterrupt):
                with launcher.managed() as (model, _, _):
                    model.verify()
                    raise KeyboardInterrupt
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))

    def test_concurrent_active_session_rejects_duplicate_without_touching_server(self):
        pid_file = self.root / "active.pid"
        body = ("import time\n"
                "with launcher.managed():\n"
                "    print('READY', flush=True)\n"
                "    time.sleep(30)\n")
        self._control(pid_file=str(pid_file))
        p1 = self._spawn_raven(body)
        self._expect_line(p1, "READY")
        active_pid = int(pid_file.read_text())
        self._cleanup_pids.append(active_pid)
        try:
            with patch.object(launcher, "_ROOT", self.root), self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "conflict")
            self.assertTrue(_alive(active_pid))
            os.kill(p1.pid, signal.SIGKILL)  # an orphaned server keeps holding the lock
            p1.wait(timeout=5)
            with patch.object(launcher, "_ROOT", self.root), self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "conflict")
        finally:
            os.kill(active_pid, signal.SIGKILL)
            self.assertTrue(self._wait_dead(active_pid))

    def test_external_server_remains_running_and_untouched(self):
        # Start an independent external server on a real loopback port
        import socket
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        external = subprocess.Popen(
            [str(self.server), "--port", str(port), "--alias", "external-server"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        self._cleanup_procs.append(external)
        time.sleep(0.25)
        with (patch.object(launcher, "_ROOT", self.root), redirect_stdout(io.StringIO()) as out):
            status = main(["--endpoint", f"http://127.0.0.1:{port}/v1/chat/completions",
                           "--model", "external-server", "Say OK"])
        self.assertEqual((status, out.getvalue().strip()), (0, "OK"))
        self.assertIsNone(external.poll())
        self.assertFalse((self.root / ".raven").exists())
