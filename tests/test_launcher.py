from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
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

    def test_default_selection_prioritizes_only_local_kapitsa_on_apple_silicon(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch("raven.launcher._ROOT", root), patch("raven.launcher._apple_silicon", return_value=True) as apple:
            self.assertEqual(launcher._engine(None, None, None), "llama")
            executable = root / "bin/kapitsa/kapitsa"
            executable.parent.mkdir(parents=True)
            executable.touch()
            self.assertEqual(launcher._engine(None, None, None), "kapitsa")
            self.assertEqual(launcher._engine(None, Path("a.gguf"), None), "llama")
            self.assertEqual(launcher._engine("llama", None, None), "llama")
            apple.return_value = False
            self.assertEqual(launcher._engine(None, None, None), "llama")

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
