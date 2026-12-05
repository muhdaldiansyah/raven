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
from raven.__main__ import _TerminalMarkdown, _interactive, _recent, main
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
        child.wait.side_effect = [subprocess.TimeoutExpired("kapitsa", 4), -9]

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

    def test_missing_kapitsa_assets_or_platform_fail_clearly_without_fallback(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch("raven.launcher._ROOT", root), patch("raven.launcher.subprocess.Popen") as popen:
            with self.assertRaisesRegex(RavenError, "Kapitsa executable is unavailable"):
                with launcher.managed():
                    pass
            _install_kapitsa(root, "#!/bin/sh\n")
            (root / launcher._MLX_HOME / "models/qwen3.5-4b-4bit/mtp.safetensors").unlink()
            with self.assertRaisesRegex(RavenError, r"Missing Kapitsa model asset \(mtp.safetensors\)"):
                with launcher.managed():
                    pass
            with patch("raven.launcher._apple_silicon", return_value=False):
                with self.assertRaisesRegex(RavenError, "requires macOS on Apple Silicon"):
                    with launcher.managed():
                        pass
        popen.assert_not_called()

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

    def test_single_prompt_streams_on_a_terminal_with_session_identity(self):
        model = Mock(model="actual-model")

        def complete(messages, *, on_text, **options):
            self.assertEqual(options["tools"], [])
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

    def test_interactive_context_uses_only_successful_turns_and_resets(self):
        model = Mock()
        responses = iter([
            Reply("Hello Alex\x1b[2J", "stop", 8, 17),
            Reply("short", "length", 20, 35),
            KeyboardInterrupt(),
            Reply("Alex", "stop", 1, 37, 16),
            Reply("I do not know", "stop", 4, 12),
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
        prompts = ["My name is Alex.", "Not completed.", "Cancelled.", "My name?", "/reset", "My name?", "/exit"]
        with (patch("builtins.input", side_effect=prompts), redirect_stdout(io.StringIO()) as out,
              redirect_stderr(io.StringIO()) as err, patch("raven.__main__.sys.stdin", Mock(isatty=Mock(return_value=True))),
              patch.object(out, "isatty", return_value=True)):
            self.assertEqual(_interactive(model, "Qwen", "Kapitsa"), 0)
        self.assertEqual(out.getvalue().count("Hello Alex\\u{1b}[2J"), 1)
        self.assertIn("16 cached", out.getvalue())
        self.assertIn("short", out.getvalue())
        self.assertEqual(err.getvalue().count("[Truncated response]"), 1)
        self.assertEqual(err.getvalue().count("[Incomplete response]"), 1)
        self.assertIn("cancelled", err.getvalue())
        calls = [item.args[0] for item in model.complete.call_args_list]
        self.assertEqual([msg["role"] for msg in calls[3]], ["system", "user", "assistant", "user"])
        self.assertEqual(calls[3][1]["content"], prompts[0])
        self.assertEqual([msg["role"] for msg in calls[4]], ["system", "user"])
        self.assertTrue(all(messages[0] == calls[0][0] for messages in calls))

    def test_interactive_memory_commands_persist_and_isolate_from_github(self):
        tmp = Path(self.enterContext(TemporaryDirectory())).resolve()
        mem_dir = str(tmp / "raven-cfg" / "memory")
        model = Mock(model="actual-model")
        model.complete.side_effect = [
            Reply("You are Alex.", "stop", 4, 30),
            Reply("Still Alex.", "stop", 3, 28),
            Reply("Single prompt Alex.", "stop", 4, 30),
            Reply("No memory.", "stop", 3, 24),
            Reply("NO_ACTION", "stop", 3, 24),
        ]
        prompts = [
            "/memory",
            "/remember",
            "/remember name Alex",
            "/remember style=concise",
            "/memory",
            "Who am I?",
            "/forget style",
            "/forget missing",
            "Who am I?",
            "/exit",
        ]
        with (patch("builtins.input", side_effect=prompts), redirect_stdout(io.StringIO()) as out,
              redirect_stderr(io.StringIO()) as err, patch("raven.__main__.sys.stdin", Mock(isatty=Mock(return_value=True))),
              patch.object(out, "isatty", return_value=True)):
            self.assertEqual(_interactive(model, "Qwen", "Kapitsa", memory_dir=mem_dir), 0)
        self.assertEqual(err.getvalue(), "")
        rendered = out.getvalue()
        self.assertIn("No saved memory (", rendered)
        self.assertIn("state.json", rendered)
        self.assertIn("Usage: /remember KEY VALUE", rendered)
        self.assertIn("Remembered name.", rendered)
        self.assertIn("Remembered style.", rendered)
        self.assertIn("name: Alex\nstyle: concise", rendered)
        self.assertIn("Forgot style.", rendered)
        self.assertIn("No saved memory for missing.", rendered)

        first_sys = model.complete.call_args_list[0].args[0][0]["content"]
        second_sys = model.complete.call_args_list[1].args[0][0]["content"]
        self.assertIn('{"name":"Alex","style":"concise"}', first_sys)
        self.assertIn('{"name":"Alex"}', second_sys)
        self.assertNotIn("concise", second_sys)

        # Persists to single-prompt chat, disabled by --no-memory, and excluded from GitHub turns
        with (patch("raven.__main__.LocalModel", return_value=model),
              patch("raven.__main__._memory_dir", return_value=mem_dir),
              redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO())):
            self.assertEqual(main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                                   "--model", "actual-model", "Who am I?"]), 0)
            self.assertEqual(main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                                   "--model", "actual-model", "--no-memory", "Who am I?"]), 0)
            with patch("raven.github.which", return_value="/usr/bin/true"):
                self.assertEqual(main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                                       "--model", "actual-model", "--github-owner", "demo", "Hello"]), 1)
        single_sys = model.complete.call_args_list[2].args[0][0]["content"]
        nomem_sys = model.complete.call_args_list[3].args[0][0]["content"]
        github_sys = model.complete.call_args_list[4].args[0][0]["content"]
        self.assertIn('{"name":"Alex"}', single_sys)
        self.assertNotIn("User memory", nomem_sys)
        self.assertNotIn("User memory", github_sys)
        self.assertNotIn("Alex", github_sys)

        # Symlink memory directory fails closed
        link = tmp / "symlink-memory"
        link.symlink_to(tmp / "raven-cfg" / "memory")
        with (patch("raven.__main__.LocalModel", return_value=model),
              patch("raven.__main__._memory_dir", return_value=str(link)),
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err):
            self.assertEqual(main(["--endpoint", "http://127.0.0.1:9000/v1/chat/completions",
                                   "--model", "actual-model", "Hi"]), 1)
        self.assertIn("io - The private journal could not be opened", err.getvalue())
        self.assertEqual(model.complete.call_count, 5)

        # --no-memory with --request rejected at CLI parser
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
            main(["--no-memory", "--request", "-"])
        self.assertEqual(ex.exception.code, 2)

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

        # Invalid --max-tokens or combining with --request rejected at CLI parser
        for bad_argv in (["--max-tokens", "0", "Hi"], ["--max-tokens", "4097", "Hi"],
                         ["--max-tokens", "128", "--request", "-"]):
            with self.subTest(bad_argv=bad_argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
                main(bad_argv)
            self.assertEqual(ex.exception.code, 2)

    def test_conversation_budget_evicts_whole_old_turns(self):
        turns = (("é" * 5000, "response"), ("recent question", "recent answer"))
        self.assertEqual(_recent(turns, "a" * 2000), turns[1:])
        self.assertEqual(_recent(turns, "a" * 12001), ())
        self.assertEqual(len(_recent((("q", "a"),) * 10)), 8)


# A stand-in for `kapitsa serve`. Raven passes Kapitsa a minimal environment,
# so per-test behavior comes from a control file beside KAPITSA_HOME.
_FAKE_SERVER = """#!{python}
import http.server, json, os, signal, sys
from pathlib import Path

args = sys.argv[1:]
port = int(args[args.index("--port") + 1])
alias = args[args.index("--model-id") + 1]
control = {{}}
if home := os.environ.get("KAPITSA_HOME"):
    path = Path(home) / "control.json"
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
            payload = {{"data": [{{"id": served_alias, "active": True}}]}}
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


def _install_kapitsa(root: Path, script: str) -> Path:
    executable = root / launcher._KAPITSA
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text(script)
    executable.chmod(0o700)
    pack = root / launcher._MLX_HOME / "models/qwen3.5-4b-4bit"
    for name in launcher._MODEL_ASSETS:
        (pack / name).parent.mkdir(parents=True, exist_ok=True)
        (pack / name).write_text("fixture")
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
        self.server = _install_kapitsa(self.root, _FAKE_SERVER.format(python=sys.executable))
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
        (self.root / launcher._MLX_HOME / "control.json").write_text(json.dumps(options))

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
                self.assertFalse((self.root / ".raven/server.json").exists())

        # Startup exit failure, readiness mismatch, and KeyboardInterrupt during startup leave no child
        with patch.object(launcher, "_ROOT", self.root):
            self._control(exit_early=True)
            with self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "runtime")
            self.assertFalse((self.root / ".raven/server.json").exists())

            pid_file = self.root / "bad_alias.pid"
            self._control(wrong_alias="wrong-model", pid_file=str(pid_file))
            with self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "model_mismatch")
            child_pid = int(pid_file.read_text())
            self._cleanup_pids.append(child_pid)
            self.assertTrue(self._wait_dead(child_pid))
            self.assertFalse((self.root / ".raven/server.json").exists())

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
                self.assertFalse((self.root / ".raven/server.json").exists())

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
            self.assertFalse((self.root / ".raven/server.json").exists())

    def test_sigkill_orphan_recovered_on_next_start_including_sigkill_escalation(self):
        for ignore_term in (False, True):
            pid1_file = self.root / f"orphan_{ignore_term}.pid"
            pid2_file = self.root / f"next_{ignore_term}.pid"
            body = ("import time\n"
                    "with launcher.managed():\n"
                    "    print('READY', flush=True)\n"
                    "    time.sleep(30)\n")
            self._control(pid_file=str(pid1_file), ignore_term=ignore_term)
            p1 = self._spawn_raven(body)
            self._expect_line(p1, "READY")
            orphan_pid = int(pid1_file.read_text())
            self._cleanup_pids.append(orphan_pid)

            os.kill(p1.pid, signal.SIGKILL)
            p1.wait(timeout=5)
            time.sleep(0.1)
            self.assertTrue(_alive(orphan_pid))
            self.assertTrue((self.root / ".raven/server.json").is_file())

            self._control(pid_file=str(pid2_file))
            with (self.subTest(ignore_term=ignore_term),
                  patch.object(launcher, "_ROOT", self.root),
                  patch.object(launcher, "_STOP_SECONDS", 0.3)):
                with launcher.managed() as (model, _, _):
                    self.assertTrue(self._wait_dead(orphan_pid))
                    new_pid = int(pid2_file.read_text())
                    self._cleanup_pids.append(new_pid)
                    self.assertNotEqual(new_pid, orphan_pid)
                    model.verify()
                self.assertTrue(self._wait_dead(new_pid))
                self.assertFalse((self.root / ".raven/server.json").exists())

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
        finally:
            p1.send_signal(signal.SIGTERM)
            p1.wait(timeout=5)
            self.assertTrue(self._wait_dead(active_pid))

    def test_stale_record_never_signals_unrelated_or_pid_reused_process(self):
        # Start an unrelated process (simulating a reused PID or external server)
        unrelated = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
        self._cleanup_procs.append(unrelated)
        private = self.root / ".raven"
        private.mkdir(mode=0o700, exist_ok=True)
        # Write a stale server.json pointing to the live unrelated PID while server.lock is UNLOCKED
        stale = {"pid": unrelated.pid, "pgid": unrelated.pid, "uid": os.getuid(), "start_time": "1.0",
                 "exe": sys.executable, "port": 9999, "alias": "raven-stale"}
        launcher._write_record(private, stale)
        real_kill = os.kill
        signaled = []

        def guarded_kill(pid, sig):
            signaled.append((pid, sig))
            return real_kill(pid, sig)

        with patch.object(launcher, "_ROOT", self.root), patch("raven.launcher.os.kill", side_effect=guarded_kill):
            with launcher.managed():
                pass
        self.assertFalse(any(pid == unrelated.pid for pid, _ in signaled))
        self.assertIsNone(unrelated.poll())

    def test_locked_server_fails_closed_on_missing_corrupt_symlink_or_mismatched_identity(self):
        # Hold server.lock from a separate child to simulate an unverified orphan holding the lock
        (self.root / ".raven").mkdir(mode=0o700, exist_ok=True)
        holder = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import fcntl, os, sys, time\n"
             "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600)\n"
             "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
             "print('LOCKED', flush=True)\n"
             "time.sleep(30)\n",
             str(self.root / ".raven/server.lock")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
        self._cleanup_procs.append(holder)
        self._expect_line(holder, "LOCKED")

        # Unrelated process using the same executable script (simulating PID reuse / same binary name)
        unrelated = subprocess.Popen(
            [str(self.server), "--port", "0", "--model-id", "unrelated-external-alias"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        self._cleanup_procs.append(unrelated)
        time.sleep(0.15)
        uinfo = launcher._inspect_process(unrelated.pid)
        self.assertIsNotNone(uinfo)

        record_path = self.root / ".raven/server.json"
        decoy = self.root / "decoy.json"
        decoy.write_text("{}")

        def set_missing():
            record_path.unlink(missing_ok=True)

        def set_corrupt():
            record_path.unlink(missing_ok=True)
            record_path.write_text("{not valid json")
            record_path.chmod(0o600)

        def set_symlink():
            record_path.unlink(missing_ok=True)
            record_path.symlink_to(decoy)

        def set_pid_reuse():
            record_path.unlink(missing_ok=True)
            # Matches pid/exe/pgid/uid of unrelated process, but wrong start_time & alias
            launcher._write_record(self.root / ".raven", {
                "pid": uinfo["pid"], "pgid": uinfo["pgid"], "uid": uinfo["uid"], "start_time": "0.000001",
                "exe": uinfo["exe"], "port": 65000, "alias": "raven-different-session",
            })

        def set_wrong_alias_only():
            record_path.unlink(missing_ok=True)
            # Even with exact start_time and exe, missing raven alias rejects termination
            launcher._write_record(self.root / ".raven", {
                "pid": uinfo["pid"], "pgid": uinfo["pgid"], "uid": uinfo["uid"], "start_time": uinfo["start_time"],
                "exe": uinfo["exe"], "port": 65000, "alias": "raven-not-in-argv",
            })

        for label, prepare in (("missing", set_missing), ("corrupt", set_corrupt), ("symlink", set_symlink),
                               ("pid_reuse", set_pid_reuse), ("wrong_alias", set_wrong_alias_only)):
            prepare()
            with (self.subTest(case=label), patch.object(launcher, "_ROOT", self.root),
                  patch("raven.launcher.os.kill") as sig):
                with self.assertRaises(RavenError) as err:
                    with launcher.managed():
                        pass
                self.assertEqual(err.exception.code, "conflict")
                sig.assert_not_called()
            self.assertIsNone(unrelated.poll())
            self.assertIsNone(holder.poll())

    def test_recovery_handles_permission_error_and_cancellation_safely(self):
        private = self.root / ".raven"
        private.mkdir(mode=0o700, exist_ok=True)
        holder = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import fcntl, os, sys, time\n"
             "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600)\n"
             "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
             "print('LOCKED', flush=True)\n"
             "time.sleep(30)\n",
             str(private / "server.lock"), "--port", "61111", "--alias", "raven-permtest1234"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
        self._cleanup_procs.append(holder)
        self._expect_line(holder, "LOCKED")
        info = launcher._inspect_process(holder.pid)
        launcher._write_record(private, {
            "pid": info["pid"], "pgid": info["pgid"], "uid": info["uid"], "start_time": info["start_time"],
            "exe": info["exe"], "port": 61111, "alias": "raven-permtest1234",
        })

        # PermissionError during signaling fails closed with conflict and keeps record intact
        with (patch.object(launcher, "_ROOT", self.root),
              patch("raven.launcher.os.kill", side_effect=PermissionError("denied")) as sig):
            with self.assertRaises(RavenError) as err:
                with launcher.managed():
                    pass
            self.assertEqual(err.exception.code, "conflict")
            sig.assert_called_once_with(holder.pid, signal.SIGTERM)
            self.assertTrue((private / "server.json").is_file())

        # Cancellation during recovery aborts cleanly without deleting record or starting duplicate
        with (patch.object(launcher, "_ROOT", self.root),
              patch("raven.launcher.os.kill"),
              patch("raven.launcher._wait_lock", side_effect=KeyboardInterrupt)):
            with self.assertRaises(KeyboardInterrupt):
                with launcher.managed():
                    pass
            self.assertTrue((private / "server.json").is_file())
            self.assertIsNone(holder.poll())

    def test_external_server_remains_running_and_untouched(self):
        # Start an independent external server on a real loopback port
        import socket
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        external = subprocess.Popen(
            [str(self.server), "--port", str(port), "--model-id", "external-server"],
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
