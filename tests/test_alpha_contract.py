"""User-facing alpha contract: output ceiling, visible tool scope, operand order and explicit setup."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.agent.calculations import calculate
from raven.chat.session import ConversationSession
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.errors import RavenError
from raven.owner import console
from raven.tui.foreground import InteractiveSession


class OutputCeilingTests(unittest.TestCase):
    def test_requested_ceiling_bounds_every_tool_step_with_a_large_context(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            seen = []

            def fake_stream(_port, _alias, payload, **_kwargs):
                seen.append(payload["max_tokens"])
                if len(seen) == 1:
                    return _StreamOutcome("", "tool_calls", 100, 10, 40.0,
                                          tool_calls=(ToolCall("c1", "list_files", "{}"),))
                return _StreamOutcome("Done.", "stop", 150, 5, 40.0)

            with patch("raven.chat.turn._count_context_tokens", return_value=100), \
                    patch("raven.agent.loop._stream_completion", side_effect=fake_stream):
                reply = run_agent_turn(1234, "alias", "List files", agent=agent, max_tokens=64,
                                       context_size=32768,
                                       on_authorize=lambda _request: AuthorizationDecision(True))
        self.assertEqual(reply.text, "Done.")
        self.assertEqual(seen, [64, 64])

    def test_truncated_tool_call_names_the_ceiling_and_the_remedy(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            events, step = [], [0]

            def fake_stream(_port, _alias, _payload, **_kwargs):
                step[0] += 1
                if step[0] == 1:
                    return _StreamOutcome("", "length", 100, 64, 40.0, tool_calls=(
                        ToolCall("c1", "write_file", '{"path": "a.txt", "content": "x'),))
                return _StreamOutcome("Stopped.", "stop", 150, 5, 40.0)

            with patch("raven.chat.turn._count_context_tokens", return_value=100), \
                    patch("raven.agent.loop._stream_completion", side_effect=fake_stream):
                run_agent_turn(1234, "alias", "Write a.txt", agent=agent, max_tokens=64, context_size=32768,
                               on_event=events.append)
            self.assertFalse((Path(tmp) / "a.txt").exists())
        message = next(e.message for e in events if e.kind == "tool_error")
        self.assertIn("64-token output limit", message)
        self.assertIn("--max-tokens", message)


class CalculationContractTests(unittest.TestCase):
    """The evaluator is exact; the operand order is the model's proposal and stays visible."""

    def test_operand_order_changes_the_result_and_the_summary_shows_it(self):
        question = "What is 7 minus 2?"
        results = {expr: calculate({"expression": expr}, None, question) for expr in ("7-2", "2-7", "2+7")}
        self.assertEqual({e: r.output for e, r in results.items()}, {"7-2": "5", "2-7": "-5", "2+7": "9"})
        self.assertEqual(results["7-2"].summary, "7-2 = 5")
        self.assertEqual(results["2-7"].summary, "2-7 = -5")

    def test_values_outside_the_question_are_rejected(self):
        with self.assertRaises(RavenError):
            calculate({"expression": "7-3"}, None, "What is 7 minus 2?")


class ToolScopeTests(unittest.TestCase):
    def test_chat_reports_no_tools_and_workspace_reports_standing_reads(self):
        with TemporaryDirectory() as tmp:
            chat = InteractiveSession(None, None, 64)
            self.assertIn("Tools: none", chat.tools_status())
            self.assertIn("/workspace DIR", chat.workspace_command("/workspace"))
            granted = chat.workspace_command(f"/workspace {tmp}")
            self.assertIn("without asking", granted)
            self.assertIn("ask first", granted)
            status = chat.tools_status()
            self.assertIn(str(Path(tmp).resolve()), status)
            self.assertIn("calculate", status)
            self.assertIn("run_command", status)
            revoked = chat.workspace_command("/chat")
            self.assertIn("/reset", revoked)
            self.assertIn("Ask before each file operation", chat.tools_status())

    def test_unsupported_template_cannot_guess_a_workspace_result(self):
        from raven.engine.control import ModelCapabilities
        from raven.tui.foreground import Foreground
        manager = Mock(capabilities=ModelCapabilities(tools=False))
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            chat = InteractiveSession(manager, agent, 64)
            self.assertIn("Tools unavailable", chat.tools_status())
            op = Foreground(manager, None, agent, "Read notes.txt", 64, False)
            with patch("raven.tui.foreground.run_agent_turn") as generate:
                with self.assertRaisesRegex(RavenError, "/workspace off.*/model"):
                    op.generate(1, "local", Mock(), on_text=None, on_event=None, on_authorize=None, on_notice=None)
                generate.assert_not_called()
                op.finish()
            self.assertFalse(agent.ledger.snapshot())

    def test_template_without_calls_refuses_grant_and_one_shot_generation(self):
        from raven.app import _stateless
        from raven.engine.control import ModelCapabilities
        caps = ModelCapabilities(tools=False, context=8192)
        chat = InteractiveSession(Mock(capabilities=caps), None, 64)
        with TemporaryDirectory() as tmp:
            self.assertIn("/model", chat.workspace_command(f"/workspace {tmp}"))
            self.assertIsNone(chat.agent)
            with patch("raven.app.managed_server") as server, \
                    patch("raven.app._runtime_capabilities", return_value=caps), \
                    patch("raven.app._run_turn") as generate:
                server.return_value.__enter__.return_value.connection = (1, "local", Mock(), "")
                with self.assertRaisesRegex(RavenError, "no tool-call support"):
                    _stateless(Mock(csv=False, csv_calc=False, edit=False), build_agent_session(tmp))
                generate.assert_not_called()

    def test_conversation_agent_reports_approval_scope(self):
        from raven.agent import conversation_agent
        with TemporaryDirectory() as tmp:
            chat = InteractiveSession(None, conversation_agent(tmp), 64)
            status = chat.tools_status()
        self.assertIn("Ask before each file operation", status)
        self.assertIn("run_command", status)


class RegistryBoundaryTests(unittest.TestCase):
    """The release-gate checks from the review, through the real registry and without a model."""

    def test_csv_query_denied_write_and_denied_command(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sales.csv").write_text("region,grams\nLab,0.1\nLab,0.2\nHome,3.7\n", encoding="utf-8")
            agent = build_agent_session(root)
            deny = lambda _request: AuthorizationDecision(False, "declined")  # noqa: E731
            question = "Total grams by region in sales.csv"
            result, effect = agent.registry.dispatch(
                "query_csv", '{"path": "sales.csv", "view": "SELECT region, SUM(grams) FROM data GROUP BY region"}',
                question=question, workspace_root=str(root))
            self.assertTrue(result.ok, result.error)
            self.assertIn("3/3 rows", result.output)
            self.assertIn('"SUM(grams)": "0.3"', result.output)
            self.assertIn('"SUM(grams)": "3.7"', result.output)
            result, effect = agent.registry.dispatch(
                "write_file", '{"path": "new.txt", "content": "x"}', authorizer=deny,
                question="Create new.txt", workspace_root=str(root))
            self.assertEqual((result.ok, effect.status), (False, "denied"))
            self.assertFalse((root / "new.txt").exists())
            result, effect = agent.registry.dispatch(
                "run_command", '{"command": "git status"}', authorizer=deny,
                question="Run git status", workspace_root=str(root))
            self.assertEqual((result.ok, effect.status), (False, "denied"))


class OwnerGuidanceTests(unittest.TestCase):
    def test_unreachable_reflection_is_not_advertised(self):
        self.assertNotIn("/reflect", console.HELP)

    def test_project_memory_names_the_folder_it_uses(self):
        with TemporaryDirectory() as home, TemporaryDirectory() as cwd, patch("pathlib.Path.cwd",
                                                                              return_value=Path(cwd)):
            owner = console.Owner(Path(home))
            reply = owner.command("/memory project", None, ConversationSession())
        self.assertIn(str(Path(cwd).resolve()), reply)
        self.assertIn("folder Raven started in", reply)


class UnsupportedModelTests(unittest.TestCase):
    """A GGUF the runtime cannot chat with is explained, not reported as a bare HTTP status."""

    class _Response:
        def __init__(self, status, body):
            self.status, self.body = status, body

        def read(self, _limit):
            return self.body

    def decode(self, status, body):
        from raven.engine.stream import _decode_response
        return _decode_response(self._Response(status, body), "alias", False, lambda: False, lambda *_: None)

    def test_not_supported_error_names_the_reason_and_the_remedy(self):
        body = b'{"error":{"code":501,"message":"This model is a decision model without text generation",' \
               b'"type":"not_supported_error"}}'
        with self.assertRaises(RavenError) as caught:
            self.decode(501, body)
        message = str(caught.exception)
        self.assertIn("decision model without text generation", message)
        self.assertIn("/model", message)

    def test_unreadable_501_body_still_reports_the_remedy(self):
        with self.assertRaises(RavenError) as caught:
            self.decode(501, b"\x00not json\x1b[31m")
        self.assertEqual(str(caught.exception),
                         "The model server does not support chat with the selected model. "
                         "Choose another model with /model.")

    def test_other_statuses_are_unchanged(self):
        with self.assertRaisesRegex(RavenError, "^The model server returned HTTP 503$"):
            self.decode(503, b"{}")


if __name__ == "__main__":
    unittest.main()
