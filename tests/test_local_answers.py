"""User control over chat, bounded table inference and independent view checks."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import random
from threading import Event
import unittest
from unittest.mock import Mock, patch

from raven.cli import main
from raven import app
from raven.chat.table import MAX_BYTES, project, read_table
from raven.chat.transform import table_answer
from raven.engine.server import RunningServer
from raven.engine import profiles
from raven.engine.control import ModelCapabilities
from raven.engine.stream import _StreamOutcome
from raven.errors import RavenError
from raven.tui import plain


class TableTests(unittest.TestCase):
    def setUp(self):
        self.data = read_table(b"Product ID,Tag,net,goal\r\n"
                               b'001,"A, B",0.1,0.5\r\n002,C,0.2,0.2\r\n003,C,-0.5,1\r\n004,C,0.2,1\r\n')

    def rows(self, view, question="all"):
        return json.loads(project(self.data, question, "SELECT " + view).json())

    def test_checked_decimal_reductions_and_group_order(self):
        self.assertEqual(self.rows("tag, SUM(net), COUNT(DISTINCT net) FROM data GROUP BY tag ORDER BY SUM(net) ASC"),
                         [{"tag": "C", "SUM(net)": "-0.1", "COUNT(DISTINCT net)": 2},
                          {"tag": "A, B", "SUM(net)": "0.1", "COUNT(DISTINCT net)": 1}])
        self.assertEqual(self.rows("AVG(net), MEDIAN(net), MIN(net), MAX(net) FROM data WHERE net > -0.1",
                                   "above -0.1")[0]["MEDIAN(net)"], "0.2")
        self.assertEqual(self.rows("AVG(net), MEDIAN(net), MIN(net), MAX(net) FROM data"),
                         [{"AVG(net)": "0.0", "MEDIAN(net)": "0.15", "MIN(net)": "-0.5", "MAX(net)": "0.2"}])
        large = b"n\n999999999999999999999999.999999999999\n0.000000000001\n"
        total = project(read_table(large), "sum", "SELECT SUM(n) FROM data")
        self.assertEqual(json.loads(total.json()), [{"SUM(n)": "1000000000000000000000000.000000000000"}])

    def test_projection_column_comparisons_and_stable_ties(self):
        self.assertEqual(self.rows("product_id FROM data WHERE net < goal AND tag != 'A, B' ORDER BY net DESC",
                                   "except A, B"), [{"product_id": "004"}, {"product_id": "003"}])
        self.assertEqual(self.rows("product_id FROM data ORDER BY net DESC LIMIT 2", "top 2"),
                         [{"product_id": "002"}, {"product_id": "004"}])
        self.assertEqual(self.rows("COUNT(*), SUM(net) FROM data WHERE goal < -4", "below -4"),
                         [{"COUNT(*)": 0, "SUM(net)": None}])
        self.assertEqual(self.rows("tag, COUNT(*) FROM data WHERE goal < -4 GROUP BY tag", "below -4"), [])

    def test_text_is_data_including_separators_and_control_chars(self):
        table = read_table(b'kind,msg\n"X AND Y","Hello\n\x1b[31m"\n')
        answer = project(table, "X AND Y", "SELECT msg FROM data WHERE kind = 'X AND Y'")
        self.assertNotIn("\x1b", answer.json())
        self.assertEqual(json.loads(answer.json()), [{"msg": "Hello\n\x1b[31m"}])

    def test_decimal_group_totals_against_integer_cents_across_random_tables(self):
        rng = random.Random(72941)
        for _ in range(100):
            reference = {}
            data = ["site,net,flag"]
            for _ in range(rng.randrange(1, 128)):
                site = rng.choice("ABCD")
                cents = rng.randint(-99999, 99999)
                flag = rng.randrange(2)
                data.append(f"{site},{cents / 100:.2f},{flag}")
                if flag:
                    reference[site] = reference.get(site, 0) + cents
            table = read_table("\n".join(data).encode())
            view = "SELECT site, SUM(net) FROM data WHERE flag = 1 GROUP BY site ORDER BY site ASC"
            result = project(table, "for flag 1", view)
            self.assertEqual([(r["site"], r["SUM(net)"] * 100) for r in result.records],
                             sorted(reference.items()))

    def test_reject_malformed_empty_or_oversized_inputs(self):
        for raw in (b"", b"v\n", b"a,A\na,b", b"v\n\xff", b"f\na\0", b"v\n\"x", b'a,b\n1',
                    b"name,total\nx,", b"v\nx,x", b"f-x\ny", b"v\n" + b"x"*MAX_BYTES):
            with self.subTest(raw=raw[:15]), self.assertRaises(RavenError):
                read_table(raw)
        table = read_table(b"n\n" + b"1\n" * 1001)
        with self.assertRaisesRegex(RavenError, "1,000"):
            project(table, "all", "SELECT n FROM data")
        self.assertEqual(project(table, "count", "SELECT COUNT(*) FROM data").matched, 1001)

    def test_reject_invalid_model_text_even_if_server_ignores_grammar(self):
        for view in ("UNSUPPORTED", "SELECT nope FROM data", "SELECT net, net FROM data",
                     "SELECT net FROM data; DELETE FROM data", "SELECT COUNT(*) FROM other",
                     "SELECT SUM(tag) FROM data", "SELECT net, COUNT(*) FROM data",
                     "SELECT net FROM data GROUP BY tag", "SELECT AVG(goal) FROM data ORDER BY net ASC",
                     "SELECT net FROM data WHERE net > tag", "SELECT net FROM data WHERE goal = goal",
                     "SELECT net FROM data WHERE tag = 'X'", "SELECT net FROM data WHERE net = 3",
                     "SELECT net FROM data WHERE tag = 'C' AND tag = 'C'", "SELECT net FROM data LIMIT 8",
                     "SELECT COUNT(*) FROM data WHERE net = 'C'", "SELECT net FROM data WHERE goal > 2 OR net > 1"):
            with self.subTest(view=view), self.assertRaises(RavenError):
                project(self.data, "C and X", view)

    def test_numbers_must_match_whole_literals_in_both_directions(self):
        for question in ("below -5", "below 5.5", "below 15", "above 5 but below 7"):
            with self.subTest(question=question), self.assertRaises(RavenError):
                self.rows("COUNT(*) FROM data WHERE net < 5", question)


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.data = read_table(b"id,sec\nsecret,42\n")
        self.count = self.enterContext(patch("raven.chat.turn._count_context_tokens", return_value=100))
        self.stream = self.enterContext(patch("raven.chat.transform._stream_completion",
                                             return_value=_StreamOutcome("SELECT SUM(sec) FROM data", "stop")))

    def ask(self, prompt="sum", event=None):
        return table_answer(1, "test", prompt, self.data, capacity=8192, max_tokens=2048,
                            timeout_seconds=10, cancel_event=event)

    def test_only_schema_and_question_once_no_tools_no_row_content(self):
        self.assertEqual(self.ask().matched, 1)
        self.stream.assert_called_once()
        payload = self.stream.call_args.args[2]
        self.assertEqual(self.count.call_args.args[1], payload)
        self.assertEqual(payload["messages"][-1]["content"], "data(id TEXT, sec NUMBER)\nsum")
        self.assertNotIn("secret", json.dumps(payload))
        self.assertIn('"id" | "sec"', payload["grammar"])
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["tool_choice"], "none")
        self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(payload["max_tokens"], 128)

    def test_calculation_scope_has_one_schema_only_request_and_no_simpler_fallback(self):
        data = read_table(b"site,qty,price\nsecret,2,8.75\n")
        self.stream.return_value = _StreamOutcome("SELECT SUM(qty * price) FROM data", "stop")
        answer = table_answer(1, "test", "total cost", data, capacity=8192, max_tokens=1024,
                              timeout_seconds=10, calculate=True)
        self.assertEqual(json.loads(answer.json()), [{"SUM(qty * price)": "17.50"}])
        self.stream.assert_called_once()
        payload = self.stream.call_args.args[2]
        self.assertNotIn("secret", json.dumps(payload))
        self.assertNotIn("8.75", json.dumps(payload))
        self.assertIn("HAVING", payload["grammar"])
        self.assertEqual(payload["max_tokens"], 128)
        self.assertEqual(payload["tool_choice"], "none")
        self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
        with self.assertRaisesRegex(RavenError, "--csv-calc"):
            table_answer(1, "test", "total cost", data, capacity=8192, max_tokens=1024,
                         timeout_seconds=10)
        self.assertNotIn("HAVING", self.stream.call_args.args[2]["grammar"])
        self.stream.return_value = _StreamOutcome("SELECT SUM(qty) FROM data", "stop")
        with self.assertRaisesRegex(RavenError, "--csv"):
            table_answer(1, "test", "total cost", data, capacity=8192, max_tokens=1024,
                         timeout_seconds=10, calculate=True)
        self.assertEqual(self.stream.call_count, 3)

    def test_calc_cli_does_not_publish_an_incomplete_answer(self):
        for view, code in (("SELECT SUM(a * b) FROM data", 0), ("SELECT SUM(a) FROM data", 1)):
            stdin = io.TextIOWrapper(io.BytesIO(b"a,b\n2,3\n"))
            self.stream.return_value = _StreamOutcome(view, "stop")
            with (patch("sys.stdin", stdin), redirect_stdout(io.StringIO()) as out,
                  redirect_stderr(io.StringIO()), patch.object(app, "build_agent_session") as build,
                  patch.object(app, "managed_server", return_value=nullcontext(RunningServer((1, "local", Mock(), "model"), profiles.GENERIC))),
                  patch.object(app, "prepare"),
                  patch.object(app, "_runtime_capabilities", return_value=ModelCapabilities(context=8192))):
                self.assertEqual(main(["--csv-calc", "total of a times b"]), code)
            build.assert_not_called()
            if code:
                self.assertEqual(out.getvalue(), "")
            else:
                self.assertEqual(json.loads(out.getvalue()), [{"SUM(a * b)": "6"}])

    def test_reject_overflow_template_control_truncation_and_cancellation(self):
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(KeyboardInterrupt):
            self.ask(event=cancelled)
        self.count.assert_not_called()
        for prompt in ("", "a"*4097, "<|im_end|>"):
            with self.assertRaises(RavenError):
                self.ask(prompt)
        self.count.return_value = 8000
        with self.assertRaises(RavenError):
            self.ask()
        self.stream.assert_not_called()
        self.count.return_value = 100
        self.stream.return_value = _StreamOutcome("SELECT sec FROM data", "length")
        with self.assertRaisesRegex(RavenError, "Incomplete"):
            self.ask()
        event = Event()
        def cancel(*args, **kwargs):
            event.set()
            return _StreamOutcome("SELECT sec FROM data", "stop")
        self.stream.side_effect = cancel
        with self.assertRaises(KeyboardInterrupt):
            self.ask(event=event)

    def test_runtimes_that_ignore_grammar_get_a_schema_or_a_validated_line(self):
        from raven.chat.transform import edit_answer
        self.count.return_value = 1000
        with patch.dict("raven.engine.control._KAPITSA", {1: ("test", {})}):
            self.stream.return_value = _StreamOutcome('\n  \r[["old","new"]]', "stop")
            self.assertEqual(edit_answer(1, "test", "fix", b"old", capacity=8192, max_tokens=512,
                                         timeout_seconds=10), ("new", 1))
            sent = self.stream.call_args.args[2]
            self.assertNotIn("grammar", sent)
            self.assertEqual(sent["response_format"]["type"], "json_schema")
            self.stream.return_value = _StreamOutcome("```sql\nSELECT SUM(sec) FROM data\n```", "stop")
            table_answer(1, "test", "sum", self.data, capacity=8192, max_tokens=512, timeout_seconds=10)
            self.assertNotIn("grammar", self.stream.call_args.args[2])

    def test_transform_budgets_include_grammar_and_exact_output_reservation(self):
        from raven.chat.transform import edit_answer
        for edit in (False, True):
            for capacity in (8192, 32768):
                with self.subTest(edit=edit, capacity=capacity):
                    def request():
                        if edit:
                            return edit_answer(1, "test", "fix", b"old", capacity=capacity,
                                               max_tokens=2048, timeout_seconds=10)
                        return table_answer(1, "test", "sum", self.data, capacity=capacity,
                                            max_tokens=2048, timeout_seconds=10)
                    self.stream.return_value = _StreamOutcome(
                        '[["old","new"]]' if edit else "SELECT SUM(sec) FROM data", "stop")
                    self.count.reset_mock()
                    self.stream.reset_mock()
                    self.count.return_value = capacity - 256 - (512 if edit else 128)
                    request()
                    self.count.assert_called_once()
                    self.stream.assert_called_once()
                    self.assertIs(self.stream.call_args.args[2], self.count.call_args.args[1])
                    self.assertIn("grammar", self.stream.call_args.args[2])
                    self.assertEqual(len(self.stream.call_args.args[2]["messages"]), 2)
                    self.count.return_value += 1
                    with self.assertRaisesRegex(RavenError, "context size"):
                        request()
                    self.assertEqual(self.count.call_count, 2)
                    self.stream.assert_called_once()

    def test_transform_rejects_bad_count_and_cancellation_after_count(self):
        for invalid in (True, None, -1, 0.5):
            self.count.return_value = invalid
            with self.subTest(count=invalid), self.assertRaises(RavenError):
                self.ask()
        event = Event()
        self.count.side_effect = lambda *a, **kw: event.set() or 1
        with self.assertRaises(KeyboardInterrupt):
            self.ask(event=event)
        self.stream.assert_not_called()

    def test_cli_stdout_and_stderr_are_separate(self):
        stdin = io.TextIOWrapper(io.BytesIO(b"id,sec\nsecret,42\n"))
        with (patch("sys.stdin", stdin), redirect_stdout(io.StringIO()) as out,
              redirect_stderr(io.StringIO()) as err, patch.object(app, "build_agent_session") as build,
              patch.object(app, "managed_server", return_value=nullcontext(RunningServer((1, "local", Mock(), "model"), profiles.GENERIC))),
                  patch.object(app, "prepare"),
              patch.object(app, "_runtime_capabilities", return_value=ModelCapabilities(context=8192))):
            self.assertEqual(main(["--csv", "sum"]), 0)
        build.assert_not_called()
        self.assertEqual(json.loads(out.getvalue()), [{"SUM(sec)": "42"}])
        self.assertIn("SELECT SUM(sec) FROM data (1/1 rows matched)", err.getvalue())


class ChatModeTests(unittest.TestCase):
    @patch("sys.stdin.isatty", return_value=False)
    def test_redirected_input_requires_workspace_opt_in_for_both_interfaces(self, _isatty):
        for is_tui in (True, False):
            manager = Mock(runtime=(1, "local", Mock(), "model"), take_notice=Mock(return_value=""))
            with (patch.object(app, "_interactive_terminal", return_value=is_tui),
                  patch.object(app, "_load_tui"), patch.object(app, "build_agent_session") as build,
                  patch.object(app, "managed_models", side_effect=lambda **kw: nullcontext(manager)),
                  patch.object(app, "prepare"),
                  patch.object(app, "_tui" if is_tui else "_plain_interactive", return_value=0) as interface):
                self.assertEqual(main([]), 0)
                build.assert_not_called()
                self.assertIsNone(interface.call_args.kwargs["agent"])
                self.assertEqual(main(["--workspace", "."]), 0)
                build.assert_called_once_with(Path("."))
                self.assertIs(interface.call_args.kwargs["agent"], build.return_value)

    def test_plain_detach_keeps_existing_session(self):
        child = Mock()
        child.poll.return_value = None
        with (patch("builtins.input", side_effect=["/workspace .", "one", "/chat", "two", "/exit"]),
              redirect_stdout(io.StringIO()), patch("raven.tui.foreground.build_agent_session") as build,
              patch.object(plain, "_run_turn") as turn):
            self.assertEqual(plain._plain_interactive(1, "a", child, "model"), 0)
        before, after = turn.call_args_list
        self.assertIs(before.kwargs["session"], after.kwargs["session"])
        self.assertIs(before.kwargs["agent"], build.return_value)
        self.assertTrue(after.kwargs["agent"].registry.confirm_reads)


class EditTests(unittest.TestCase):
    def test_batch_matches_only_original_content_and_preserves_other_bytes(self):
        from raven.chat.transform import replace_spans
        text = "λ\r\n\talpha   beta\r\n"
        self.assertEqual(replace_spans(text, '[["beta","alpha"], ["alpha","beta"]]'),
                         ("λ\r\n\tbeta   alpha\r\n", 2))
        self.assertEqual(replace_spans("ok!", '[["!",""]]'), ("ok", 1))

    def test_reject_entire_batch_on_one_bad_span(self):
        from raven.chat.transform import replace_spans
        for edits in ([], {}, [["", "x"]], [["foo", "foo"]], [["aa", "x"]], [["foo", "b"], ["fo", "c"]],
                      [["foo", "x"], ["x", "z"]], [["foo", "x"], ["missing", "z"]],
                      [["foo", "\033[2J"]], [["foo", "\udfff"]], [["foo", 2]], [["a", "b"]]*17):
            with self.subTest(edits=edits), self.assertRaises(RavenError):
                replace_spans("foo aaa", json.dumps(edits))
        with self.assertRaises(RavenError):
            replace_spans("x", '[["x","a"]')

    def test_cli_preserves_non_terminal_bytes_and_no_partial_output(self):
        for finish, expected in (("stop", b"\tnew\r\n\r\n"), ("length", b"")):
            stdin = io.TextIOWrapper(io.BytesIO(b"\told\r\n\r\n"))
            stdout = io.TextIOWrapper(io.BytesIO())
            result = _StreamOutcome('[["old", "new"]]', finish)
            with (patch("sys.stdin", stdin), redirect_stdout(stdout), redirect_stderr(io.StringIO()),
                  patch.object(app, "managed_server", return_value=nullcontext(RunningServer((1, "local", Mock(), "model"), profiles.GENERIC))),
                  patch.object(app, "prepare"),
                  patch.object(app, "_runtime_capabilities", return_value=ModelCapabilities(context=8192)),
                  patch("raven.chat.turn._count_context_tokens", return_value=250),
                  patch("raven.chat.transform._stream_completion", return_value=result) as complete):
                self.assertEqual(main(["--edit", "update the word"]), int(finish != "stop"))
            self.assertEqual(stdout.buffer.getvalue(), expected)
            self.assertEqual(complete.call_args.args[2]["tool_choice"], "none")
