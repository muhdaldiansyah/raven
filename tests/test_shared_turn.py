"""Regressions at the shared foreground, archive and server boundaries."""
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.agent import build_agent_session
from raven.chat import turn as chat
from raven.chat.context_projection import ProjectionError
from raven.chat.session import ConversationSession
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.errors import RavenError, StreamCleanupError
from raven.tui.foreground import Foreground
from test_compaction_dependency_contract import count, fixture, run


class SharedTurnTests(unittest.TestCase):
    def setUp(self):
        self.agent = build_agent_session(self.enterContext(TemporaryDirectory()))

    def test_chat_and_workspace_measure_once_and_share_their_actual_prefix(self):
        mgr, summarize, chat_send = fixture(self, turns=1, words=8)
        session = mgr.session
        with patch("raven.models.manager.Warmup") as warm, \
                patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome("OK", "stop")) as tools_send:
            for agent in (None, self.agent, None):
                with self.subTest(workspace=bool(agent)):
                    mgr.prepare(session, 2048, tools=agent.prompt if agent else None)
                    prefix = warm.call_args.args[1]
                    chat._count_context_tokens.reset_mock()
                    attempt = session.state.attempt
                    turn = Foreground(mgr, session, agent, "Hello", 2048, True)
                    with patch.object(chat, "fit_recovery", wraps=chat.fit_recovery) as recover:
                        reply = run(turn)
                    self.assertIs(recover.call_args.kwargs["archive"], session.state.turns)
                    chat._count_context_tokens.assert_called_once()
                    measured = chat._count_context_tokens.call_args.args[1]
                    dispatched = (tools_send if agent else chat_send).call_args.args[2]
                    self.assertEqual(measured["messages"], dispatched["messages"])
                    self.assertEqual(prefix["messages"][:-1], dispatched["messages"][:-1])
                    self.assertEqual(prefix["messages"][-1]["content"], "")
                    self.assertEqual(prefix["max_tokens"], 1)
                    self.assertEqual("tools" in prefix, bool(agent))
                    for field in ("tools", "tool_choice", "parallel_tool_calls"):
                        self.assertEqual(prefix.get(field), dispatched.get(field))
                    self.assertEqual(reply.context_usage[0], count(measured))
                    self.assertTrue(turn.finish(reply))
                    self.assertEqual(session.state.attempt, attempt + 1)
                    session.reset()
                    mgr.warm()
                    self.assertEqual("tools" in warm.call_args.args[1], bool(agent))
            self.assertEqual(chat_send.call_count, 2)
            tools_send.assert_called_once()
        summarize.assert_not_called()
        self.assertEqual(self.agent.ledger.snapshot(), ())

    def test_completed_actions_survive_ledger_rollover(self):
        from raven.agent import ActionClass, AuthorizationDecision, EffectLedger, EffectRecord

        self.agent.ledger = ledger = EffectLedger(max_records=2)
        for path in ("old.txt", "older.txt"):
            ledger.record(EffectRecord("write_file", ActionClass.WORKSPACE_WRITE, path, "ok"))
        turn = Foreground(None, None, self.agent, "Save new.txt", 128, False)
        result, effect = self.agent.registry.dispatch(
            "write_file", '{"path":"new.txt","content":"done"}',
            authorizer=lambda request: AuthorizationDecision(True), ledger=ledger,
        )
        self.assertTrue(result.ok, result.error)
        self.assertEqual(turn.completed_actions(), [effect.summary])
        self.assertIn("new.txt", effect.summary)
        self.assertEqual(len(ledger.snapshot()), 2)

    def test_first_workspace_prefill_is_bounded_and_contains_tools(self):
        session = ConversationSession()
        tools = self.agent.prompt
        with patch.object(chat, "_count_context_tokens", return_value=1500) as measure:
            payload = chat.next_prefix_payload(1234, "local", session.state, 1024, tools=tools)
        measure.assert_called_once()
        self.assertEqual(measure.call_args.args[1], payload)
        self.assertEqual(payload["tools"], tools.schemas)
        self.assertEqual(session.state.covered_end, 0)
        self.assertIsNone(session.pending)

    def test_kapitsa_checkpoints_only_the_archived_query_after_temporary_references(self):
        from raven.agent.registry import Evidence
        from raven.engine.server import KAPITSA_IDENTITY
        from raven.models.registry import DEFAULT_MODEL, ModelSettings
        from raven.owner.console import Owner

        mgr, _, chat_send = fixture(self, turns=9, words=2)
        mgr.settings = ModelSettings(DEFAULT_MODEL)
        mgr.identity = KAPITSA_IDENTITY
        session = mgr.session
        session.bind_runtime("runtime", DEFAULT_MODEL, 32768, port=1234, alias="local")
        owner = Owner(self.agent.workspace.root / ".raven-owner")
        self.agent.remember(Evidence("42", label="SUM(total) in old.csv"))
        with patch("raven.models.manager.Warmup") as warm, \
                patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome("OK", "stop")) as send:
            for agent, marker in ((self.agent, "E1: SUM(total) in old.csv"), (None, "private reference")):
                turn = Foreground(mgr, session, agent, "Continue.", 64, True, owner=owner)
                with patch.object(owner, "evidence", return_value=([1], "private reference")):
                    reply = run(turn)
                body = (send if agent else chat_send).call_args.args[2]
                self.assertIn(marker, str(body))
                self.assertEqual(reply.context_usage[0], count(body))
                self.assertTrue(turn.finish(reply))
                mgr.prepare(session, 64, tools=agent.prompt if agent else None)
                prefix = warm.call_args.args[1]
                self.assertEqual(prefix["messages"][-1], {"role": "user", "content": "Continue."})
                self.assertNotIn(marker, str(prefix))
                self.assertNotIn(marker, str(session.state))
                warm.reset_mock()
            turn = Foreground(mgr, session, None, "Hello.", 64, True)
            self.assertTrue(turn.finish(run(turn)))
            mgr.prepare(session, 64)
            warm.assert_not_called()

    def test_kapitsa_waits_only_for_a_matching_fitted_checkpoint_and_cancel_still_drains(self):
        from raven.agent.registry import Evidence
        from raven.engine.server import KAPITSA_IDENTITY

        self.agent.remember(Evidence("48", label="6 * 8"))
        for case in ("match", "tools changed", "compact", "cancel"):
            with self.subTest(case=case), patch("raven.models.manager.Warmup") as start, \
                    patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome("OK", "stop")) as send:
                mgr, _, _ = fixture(self, turns=9, words=1600 if case == "compact" else 2)
                mgr.identity = KAPITSA_IDENTITY
                session = mgr.session
                session.commit(session.begin(), "Ready?", "Ready", finish="stop", query_augmented=True)
                before = session.state.turns
                mgr.prepare(session, 64, tools=self.agent.prompt)
                worker = mgr.last_warmup
                worker.done = False
                prefix = start.call_args.args[1]
                worker.matches.side_effect = lambda payload: payload == prefix
                mgr.prepare(session, 64, tools=self.agent.prompt)
                start.assert_called_once()
                worker.cancel.side_effect = lambda: setattr(worker, "done", True)
                agent = None if case == "tools changed" else self.agent
                turn = Foreground(mgr, session, agent, "Continue.", 64, True)

                def finish_chunk(timeout):
                    if case == "cancel":
                        turn.cancel()
                    else:
                        worker.done = True

                worker.join.side_effect = finish_chunk
                if case == "cancel":
                    with self.assertRaises(KeyboardInterrupt):
                        run(turn)
                    send.assert_not_called()
                    self.assertFalse(turn.finish())
                    self.assertIs(session.state.turns, before)
                else:
                    self.assertTrue(turn.finish(run(turn)))
                    if agent:
                        self.assertIn("E1: 6 * 8", str(send.call_args.args[2]))
                self.assertEqual(session.state.summary is not None, case == "compact")
                self.assertEqual(worker.join.call_count, int(case in ("match", "cancel")))
                worker.cancel.assert_called_once()
                self.assertIsNone(mgr._warmup)
                self.assertIsNone(mgr._operations.active)

    def test_changed_tool_schemas_invalidate_checked_compaction_before_publication(self):
        mgr, summarize, _ = fixture(self)
        original = mgr.session.state.turns
        turn = Foreground(mgr, mgr.session, self.agent, "Hello", 2048, True)

        def on_owner(action):
            with patch.object(self.agent.registry, "schemas", return_value=[]):
                return action()

        with patch("raven.agent.loop._stream_completion") as send, self.assertRaisesRegex(
                RavenError, "request changed"):
            run(turn, on_owner=on_owner)
        summarize.assert_called_once()
        send.assert_not_called()
        self.assertIsNone(mgr.session.state.summary)
        self.assertIs(mgr.session.state.turns, original)
        turn.finish()
        self.assertIsNone(mgr.session.pending)

    def test_workspace_only_overflow_compacts_once_without_giving_summarizer_tools(self):
        def measure(payload, **kwargs):
            return count(payload) + (5000 if payload.get("tools") else 0)

        mgr, summarize, chat_send = fixture(self, words=1200, counter=measure)
        original = mgr.session.state.turns
        turn = Foreground(mgr, mgr.session, self.agent, "Hello", 4096, True)
        with patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome("OK", "stop")) as send:
            reply = run(turn)
        first = chat._count_context_tokens.call_args_list[0].args[1]
        self.assertLess(count(first), 32768 * .85)
        self.assertGreater(measure(first), 32768 - 4096 - 256)
        summarize.assert_called_once()
        summary_payload = summarize.call_args.args[0]
        self.assertNotIn("tools", summary_payload)
        self.assertEqual(summary_payload["tool_choice"], "none")
        send.assert_called_once()
        body = send.call_args.args[2]
        self.assertEqual(body["tools"], first["tools"])
        self.assertEqual(body["messages"][0], first["messages"][0])
        self.assertEqual(reply.context_usage[0], measure(body))
        self.assertIs(mgr.session.state.turns, original)
        self.assertIsNotNone(mgr.session.state.summary)
        self.assertTrue(turn.finish(reply))
        self.assertEqual(mgr.session.state.turns[-1].user, "Hello")
        chat_send.assert_not_called()

    def test_no_stale_tool_dispatch_or_discard_of_a_newer_attempt(self):
        mgr, _, _ = fixture(self, turns=0)
        session = mgr.session
        turn = Foreground(mgr, session, self.agent, "Hello", 1024, True)
        def supersede(*args, **kwargs):
            session.begin()
            return 20
        with patch.object(chat, "_count_context_tokens", supersede), \
                patch("raven.agent.loop._stream_completion") as send, self.assertRaises(ProjectionError):
            run(turn)
        newer = session.pending
        turn.finish()
        send.assert_not_called()
        self.assertIsNotNone(newer)
        self.assertIs(session.pending, newer)

    def test_workspace_continuation_commits_with_the_available_output_budget(self):
        def measure(payload, **kwargs):
            return 32_000 if any(m["role"] == "tool" for m in payload["messages"]) else 2_000

        mgr, summarize, _ = fixture(self, turns=0, counter=measure)
        turn = Foreground(mgr, mgr.session, self.agent, "List files", 1024, True)
        tool = ToolCall("read", "list_files", "{}")
        with patch("raven.agent.loop._stream_completion", side_effect=[
                _StreamOutcome("", "tool_calls", tool_calls=(tool,)),
                _StreamOutcome("The workspace is empty.", "stop")]) as send:
            reply = run(turn)
        final = send.call_args.args[2]
        self.assertEqual(final["tool_choice"], "none")
        self.assertEqual(final["max_tokens"], 512)
        self.assertEqual(reply.output_reservation, final["max_tokens"])
        self.assertTrue(turn.finish(reply))
        self.assertIn("reserved output 512; 0 remaining input tokens", mgr.session.status())
        summarize.assert_not_called()

    def test_fatal_tool_stream_cleanup_wins_over_simultaneous_cancellation(self):
        mgr, _, _ = fixture(self, turns=0)
        turn = Foreground(mgr, mgr.session, self.agent, "Hello", 1024, True)
        def fail(*args, **kwargs):
            turn.cancel()
            raise StreamCleanupError("uncertain")
        with patch("raven.agent.loop._stream_completion", fail), self.assertRaises(StreamCleanupError):
            run(turn)
        turn.finish(fatal=True)
        self.assertIsNone(mgr.session.pending)
        self.assertTrue(mgr.owns_foreground(turn.lease))

    def test_archive_identity_numbering_and_reset(self):
        mgr, _, _ = fixture(self)
        session = mgr.session
        original = session.state.turns
        snapshot = session.compaction_snapshot()
        for i, exchange in enumerate(snapshot.exchanges):
            self.assertIs(exchange, original[i])
            self.assertEqual((exchange.exchange_id, exchange.sequence), (i, i + 1))
        turn = Foreground(mgr, session, None, "Hi", 2048, True)
        reply = run(turn)
        self.assertTrue(turn.finish(reply))
        tail = session.compaction_snapshot().exchanges
        self.assertIs(tail[0], original[session.state.covered_end])
        self.assertEqual(tail[-1].exchange_id, 10)
        session.reset()
        self.assertTrue(session.commit(session.begin(), "Hi", "OK", finish="stop"))
        self.assertEqual(session.state.turns[0].exchange_id, 0)

    def test_standing_read_changes_update_prepared_prompt(self):
        from raven.tui.foreground import InteractiveSession

        mgr, _, _ = fixture(self, turns=0)
        ws_root = self.agent.workspace.root
        from raven.agent import conversation_agent
        from raven.engine.control import ModelCapabilities
        mgr.capabilities = ModelCapabilities(tools=False, tool_text=True)
        interactive = InteractiveSession(mgr, conversation_agent("."), 1024)
        with patch("raven.models.manager.Warmup") as warm:
            interactive.prepare()
            ordinary = warm.call_args.args[1]
            self.assertIn("tools", ordinary)
            self.assertEqual(ordinary["tool_choice"], "auto")
            self.assertNotIn("Workspace root:", ordinary["messages"][0]["content"])

            msg = interactive.workspace_command(f"/workspace {ws_root}")
            self.assertIn("Workspace set to:", msg)
            workspace = warm.call_args.args[1]
            self.assertIn("tools", workspace)
            self.assertEqual(workspace["tool_choice"], "auto")
            self.assertIn(f"Workspace root: {ws_root}", workspace["messages"][0]["content"])

            msg = interactive.workspace_command("/workspace off")
            self.assertIn("Standing reads revoked", msg)
            reverted = warm.call_args.args[1]
            self.assertEqual(reverted["tools"], ordinary["tools"])
            self.assertEqual(reverted["tool_choice"], "auto")
            self.assertEqual(reverted["messages"], ordinary["messages"])

    def test_project_memory_works_in_ordinary_chat_without_workspace_tools(self):
        from raven.owner.console import Owner
        from raven.tui.foreground import InteractiveSession

        interactive = InteractiveSession(None, None, 128)
        interactive.owner = Owner(self.agent.workspace.root / ".raven-owner")
        reply = interactive.owner.command("/memory project", interactive.agent, interactive.history)
        self.assertIn("Memory on for", reply)
        self.assertIn("Disable memory", interactive.workspace_command(f"/workspace {self.agent.workspace.root}"))
