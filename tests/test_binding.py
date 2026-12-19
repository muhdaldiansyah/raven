"""Deterministic binding: what the model meant, when only one existing thing fits."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from raven.agent import build_agent_session, conversation_agent, run_agent_turn
from raven.agent.calculations import unsupported_numbers
from raven.agent.registry import Evidence
from raven.authorization import AuthorizationDecision
from raven.chat.table import conversational_view, read_table
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.errors import RavenError


def call(name, **args):
    return _StreamOutcome("", "tool_calls", tool_calls=(ToolCall("c", name, json.dumps(args)),))


class PathBindingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve() / "demo"
        (self.root / "data").mkdir(parents=True)
        (self.root / "sales.csv").write_text("region,grams\nLab,0.1\nHome,3.7\n")
        (self.root / "data/revenue.csv").write_text("region,revenue\nNorth,1200\nSouth,800\n")
        for folder in ("a", "b"):
            (self.root / folder).mkdir()
            (self.root / folder / "dup.txt").write_text(folder)
        self.agent = build_agent_session(self.root)

    def dispatch(self, name, **args):
        return self.agent.registry.dispatch(name, json.dumps(args), workspace_root=str(self.root),
                                            question="read it", authorizer=lambda r: AuthorizationDecision(True))

    def test_reads_bind_to_the_only_matching_file(self):
        for path, expected in (("demo/sales.csv", "sales.csv"), ("revenue.csv", "data/revenue.csv")):
            result, effect = self.dispatch("query_csv", path=path)
            self.assertTrue(result.ok, result.error)
            self.assertEqual(result.target_path, expected)
            self.assertIn(f"to the existing {expected!r}", result.guidance)

    def test_a_name_shared_in_another_letter_case_is_not_bound(self):
        (self.root / "data/Sales.CSV").write_text("region,grams\nX,1\n")
        result, _ = self.dispatch("query_csv", path="other/sales.csv")
        self.assertFalse(result.ok)
        self.assertIn("Existing similar paths: ", result.error)
        self.assertIn("sales.csv", result.error.partition("similar paths: ")[2])
        self.assertIn("data/Sales.CSV", result.error.partition("similar paths: ")[2])

    def test_an_invented_container_root_means_this_workspace(self):
        result, _ = self.dispatch("query_csv", path="/workspace/sales.csv")
        self.assertEqual((result.ok, result.target_path), (True, "sales.csv"))
        self.assertIn("Use 'sales.csv'", result.guidance)
        result, effect = self.dispatch("write_file", path="/workspace/new.txt", content="x")
        self.assertFalse((self.root / "new.txt").exists())
        # Only the exact path whose read was bound carries over to a change, and approval names the file.
        asked = []
        for name, args in (("read_file", {"path": "/workspace/sales.csv"}),
                           ("edit_file", {"path": "/workspace/sales.csv", "old_text": "Lab", "new_text": "Lab2"})):
            result, _ = self.agent.registry.dispatch(
                name, json.dumps(args), workspace_root=str(self.root), question="fix it", ledger=self.agent.ledger,
                authorizer=lambda r: asked.append(r) or AuthorizationDecision(True))
        self.assertTrue(result.ok, result.error)
        self.assertIn("sales.csv", asked[0].summary)
        self.assertNotIn("/workspace", asked[0].summary)

    def test_ambiguous_or_missing_paths_name_alternatives(self):
        result, _ = self.dispatch("read_file", path="dup.txt")
        self.assertIn("a/dup.txt, b/dup.txt", result.error)
        result, _ = self.dispatch("read_file", path="salse.csv")
        self.assertIn("similar paths: sales.csv", result.error)
        result, _ = self.dispatch("read_file", path="laporan.txt")
        self.assertIn("Top level: a/, b/, data/, sales.csv", result.error)

    def test_writes_are_never_redirected_and_ask_first_mode_never_lists(self):
        result, _ = self.dispatch("edit_file", path="revenue.csv", old_text="North", new_text="N")
        self.assertFalse(result.ok)
        self.assertIn("data/revenue.csv", result.error)
        self.assertIn("North", (self.root / "data/revenue.csv").read_text())
        asking = conversation_agent(self.root)
        with patch.object(asking.workspace, "locate", side_effect=AssertionError):
            asking.registry.dispatch("read_file", json.dumps({"path": "revenue.csv"}), question="x",
                                     authorizer=lambda r: AuthorizationDecision(False))

    def test_named_csv_columns_ride_with_the_request_only_when_reads_are_allowed(self):
        for agent, expected in ((self.agent, True), (conversation_agent(self.root), False)):
            with patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome("ok", "stop")) as send:
                run_agent_turn(1, "local", "Total revenue per region in revenue.csv", agent=agent)
            note = "data/revenue.csv: data(region TEXT, revenue NUMBER), 2 rows"
            self.assertEqual(note in send.call_args.args[2]["messages"][-1]["content"], expected)

    def test_csv_view_accepts_the_file_as_its_table(self):
        table = read_table(b"region,revenue\nN,1\n")
        for source in ("data", "revenue", "revenue.csv", "data/revenue.csv", "`revenue.csv`"):
            self.assertEqual(conversational_view(table, "data/revenue.csv", f"SELECT region FROM {source}"),
                             "SELECT region FROM data")


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        (self.root / "jan.csv").write_text("region,revenue\nNorth,1200\nSouth,800\n")
        (self.root / "feb.csv").write_text("region,revenue\nNorth,100\nSouth,300\n")
        self.agent = build_agent_session(self.root)

    def turn(self, prompt, *outcomes):
        with patch("raven.agent.loop._stream_completion", side_effect=outcomes):
            return run_agent_turn(1, "local", prompt, agent=self.agent)

    def test_verified_read_only_run_replays_with_new_values_and_no_model(self):
        from raven.agent import recipes
        self.assertIn("No verified answer", recipes.save(self.agent, "share"))
        self.turn("Revenue by region in jan.csv, North times 0.5",
                  call("query_csv", path="jan.csv", view="SELECT region, SUM(revenue) FROM data GROUP BY region"),
                  call("calculate", expression="E1 * 0.5"), _StreamOutcome("600", "stop"))
        self.assertIn("replay verified", recipes.save(self.agent, "share"))
        with patch("raven.agent.loop._stream_completion", side_effect=AssertionError):
            report = recipes.run(self.agent, "share", ["feb.csv", "2"])
        self.assertIn("= 100 * 2 = 200", report)
        self.assertIn("takes 2 value(s)", recipes.run(self.agent, "share", ["feb.csv"]))

    def test_unverified_or_writing_runs_are_not_recipes(self):
        from raven.agent import recipes
        self.turn("Total revenue in jan.csv", call("query_csv", path="jan.csv", view="SELECT SUM(revenue) FROM data"),
                  _StreamOutcome("2500 and 7", "stop"), _StreamOutcome("2500 and 7", "stop"))
        self.assertIsNone(self.agent.last_run)
        self.turn("Create b.txt with hi", call("write_file", path="b.txt", content="hi"), _StreamOutcome("Done", "stop"))
        self.assertIn("No verified answer", recipes.save(self.agent, "w"))


class ConversationGroundingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        (self.root / "notes.txt").write_text("Meeting at nine.\n")
        self.agent = build_agent_session(self.root)
        self.agent.remember(Evidence("2700", (), "SUM(revenue) row 1 in revenue.csv"))

    def sent(self, prompt, *outcomes):
        with patch("raven.agent.loop._stream_completion", side_effect=outcomes) as send:
            reply = run_agent_turn(1, "local", prompt, agent=self.agent)
        return reply, [c.args[2]["messages"] for c in send.call_args_list]

    def test_earlier_results_are_offered_only_to_requests_that_may_use_them(self):
        _, (messages,) = self.sent("Hello", _StreamOutcome("Hi!", "stop"))
        self.assertNotIn("Raven exact results", messages[-1]["content"])
        _, (messages,) = self.sent("Berapa persen itu dari 6250?", _StreamOutcome("?", "stop"))
        self.assertIn("E1: SUM(revenue) row 1", messages[-1]["content"])

    def test_an_unknown_result_id_is_answered_without_the_model(self):
        reply, sent = self.sent("Kalikan E99 dengan 2")
        self.assertEqual((reply.text, sent), ("E99 is not a current result. Current results: E1.", []))

    def test_asked_about_a_file_it_must_read_it_once_unless_told_not_to(self):
        reply, sent = self.sent("Ringkas isi notes.txt", _StreamOutcome("From memory", "stop"),
                                call("read_file", path="notes.txt"), _StreamOutcome("Meeting at nine.", "stop"))
        self.assertEqual(len(sent), 3)
        self.assertTrue(any("Read notes.txt with read_file" in m["content"] for m in sent[-1]))
        self.assertEqual(reply.text, "Meeting at nine.")
        for prompt in ("Jangan baca notes.txt, cukup sapa saya", 'Terjemahkan: "Baca notes.txt."'):
            reply, sent = self.sent(prompt, _StreamOutcome("Halo", "stop"))
            self.assertEqual(len(sent), 1)


class OneCallPerStepTests(unittest.TestCase):
    def test_a_second_parallel_call_is_dropped_unrun_and_the_model_is_told(self):
        from raven.engine.sse import _accumulate_tool_deltas
        slots = {}
        _accumulate_tool_deltas(slots, [{"index": 0, "function": {"name": "read_file", "arguments": "{}"}}], 0)
        _accumulate_tool_deltas(slots, [{"index": 1, "function": {"name": "delete_file", "arguments": "{}"}}], 0)
        self.assertEqual((sorted(slots), slots[0]["name"], slots[1]["name"]), ([0, 1], "read_file", "delete_file"))
        for index in range(2, 9):  # at most three later calls are kept, only to be named
            _accumulate_tool_deltas(slots, [{"index": index, "function": {"name": "x" * 500}}], 0)
        self.assertEqual((len(slots), len(slots[2]["name"])), (4, 128))
        with self.assertRaises(RavenError):
            _accumulate_tool_deltas({}, [{"index": 1, "function": {"name": "read_file"}}], 0)

        root = Path(tempfile.mkdtemp()).resolve()
        (root / "a.txt").write_text("alpha\n")
        agent = build_agent_session(root)
        first = _StreamOutcome("", "tool_calls", tool_calls=(ToolCall("1", "read_file", '{"path": "a.txt"}'),),
                               dropped=(ToolCall("", "read_file", '{"path": "a.txt"}'),))
        with patch("raven.agent.loop._stream_completion",
                   side_effect=[first, _StreamOutcome("alpha", "stop")]) as send:
            reply = run_agent_turn(1, "local", "Read a.txt", agent=agent)
        self.assertEqual([e.tool_name for e in reply.effects], ["read_file"])
        self.assertTrue(any("only your first tool call" in m["content"] for m in send.call_args.args[2]["messages"]))

    def two_actions(self, *after):
        root = Path(tempfile.mkdtemp()).resolve()
        (root / "a.txt").write_text("alpha\n")
        (root / "b.txt").write_text("beta\n")
        agent = build_agent_session(root)
        both = _StreamOutcome("", "tool_calls", tool_calls=(ToolCall("1", "read_file", '{"path": "a.txt"}'),),
                              dropped=(ToolCall("", "delete_file", '{"path": "b.txt"}'),))
        streamed = []
        with patch("raven.agent.loop._stream_completion", side_effect=[both, *after]) as send:
            reply = run_agent_turn(1, "local", "Read a.txt and delete b.txt", agent=agent, on_text=streamed.append,
                                   on_authorize=lambda request: AuthorizationDecision(True))
        return root, reply, streamed, send

    def test_a_second_action_that_never_runs_is_reported_not_done(self):
        root, reply, streamed, send = self.two_actions(_StreamOutcome("Done: read and deleted.", "stop"),
                                                       _StreamOutcome("Both done.", "stop"))
        self.assertTrue((root / "b.txt").exists())
        self.assertEqual(reply.text, "I couldn't complete the request. Not run: delete_file 'b.txt'.")
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIn("Not run: delete_file 'b.txt'. Task incomplete.", reply.verification_status)
        self.assertNotIn("done", "".join(streamed).lower().replace("not done", ""))
        self.assertTrue(any("Not run yet: delete_file 'b.txt'" in m["content"] for m in send.call_args.args[2]["messages"]))

    def test_a_second_action_proposed_again_runs_through_approval(self):
        root, reply, _, _ = self.two_actions(_StreamOutcome("Done.", "stop"), call("delete_file", path="b.txt"),
                                             _StreamOutcome("Read a.txt and deleted b.txt.", "stop"))
        self.assertFalse((root / "b.txt").exists())
        self.assertEqual([e.tool_name for e in reply.effects], ["read_file", "delete_file"])
        self.assertNotIn("Not run", reply.verification_status)
        self.assertNotEqual(reply.check_outcome, "incomplete")

    def test_a_failed_read_offers_the_existing_paths(self):
        root = Path(tempfile.mkdtemp()).resolve()
        for folder in ("a", "b"):
            (root / folder).mkdir()
            (root / folder / "dup.txt").write_text("x\n")
        agent = build_agent_session(root)
        with patch("raven.agent.loop._stream_completion", side_effect=[
                call("read_file", path="dup.txt"), _StreamOutcome("Done", "stop")]):
            reply = run_agent_turn(1, "local", "Baca dup.txt", agent=agent)
        self.assertEqual(reply.text, "I couldn't read dup.txt. Existing similar paths: a/dup.txt, b/dup.txt. "
                                     "Which one do you mean?")
        # A guess between them is refused, and the stop still names both.
        with patch("raven.agent.loop._stream_completion", side_effect=[
                call("read_file", path="dup.txt"), call("read_file", path="a/dup.txt"), call("list_files"),
                _StreamOutcome("Done", "stop")]):
            reply = run_agent_turn(1, "local", "Baca dup.txt", agent=agent)
        self.assertNotIn("ok", [e.status for e in reply.effects])
        self.assertTrue(reply.text.startswith("I couldn't read dup.txt. Existing similar paths: a/dup.txt, b/dup.txt."))


class RecipeCurrencyTests(unittest.TestCase):
    """A recipe replays current data under current permissions, and never shows an old answer."""

    def test_a_recipe_follows_the_data_and_stops_when_access_is_gone(self):
        from raven.tui.foreground import InteractiveSession
        root = Path(tempfile.mkdtemp()).resolve()
        (root / "data").mkdir()
        csv = root / "data/revenue.csv"
        csv.write_text("region,month,revenue\nNorth,Jan,1200\nNorth,Feb,1500\nSouth,Jan,1500\nEast,Jan,2050\n")
        session = InteractiveSession(None, build_agent_session(root), 512)
        view = "SELECT region, SUM(revenue) FROM data GROUP BY region"
        with patch("raven.agent.loop._stream_completion", side_effect=[
                call("query_csv", path="revenue.csv", view=view),
                call("calculate", expression="2700 / (2700 + 1500 + 2050) * 100"),  # retyped, bound to IDs
                _StreamOutcome("North is 43.2% of the total.", "stop")]):
            reply = run_agent_turn(1, "local", "Berapa persen revenue North dari total di revenue.csv?",
                                   agent=session.agent)
        self.assertEqual(reply.check_outcome, "")
        saved = session.workspace_command("/recipe save share")
        self.assertTrue(saved.startswith("Saved recipe share (2 steps, replay verified)"), saved)

        csv.write_text(csv.read_text().replace("North,Feb,1500", "North,Feb,1600"))
        with patch("raven.agent.loop._stream_completion", side_effect=AssertionError("model called")):
            rerun = session.workspace_command("/recipe share revenue.csv")
        self.assertIn("= 2800", rerun)
        self.assertIn("6350", rerun)
        self.assertIn("≈ 44.094488189", rerun)
        self.assertNotIn("43.2", rerun)
        self.assertIn("No model call", rerun)

        csv.chmod(0)
        try:
            unreadable = session.workspace_command("/recipe share revenue.csv")
        finally:
            csv.chmod(0o644)
        self.assertTrue(unreadable.startswith("✗ query_csv"), unreadable)
        self.assertNotIn("44.09", unreadable)

        revoked = (session.workspace_command("/workspace off"), session.workspace_command("/recipe share revenue.csv"))
        self.assertEqual(revoked[1], "Recipes replay standing reads. Grant them first with /workspace DIR.")
        session.workspace_command(f"/workspace {root}")
        self.assertTrue(session.workspace_command("/recipe share revenue.csv").startswith("No recipe share."))


class StatedArithmeticTests(unittest.TestCase):
    def test_stated_arithmetic_over_verified_numbers_is_verified(self):
        results = [Evidence("2700"), Evidence("6250")]
        self.assertEqual(unsupported_numbers("North: 2700 / 6250 = 43.2%", results, set(), None), set())
        self.assertEqual(unsupported_numbers("Lab: 0.3 g (0.1 + 0.2)", [Evidence("0.1"), Evidence("0.2")],
                                             set(), None), set())
        # Wrong arithmetic and unverified operands stay unverified.
        self.assertTrue(unsupported_numbers("2700 / 6250 = 0.5", results, set(), None))
        self.assertTrue(unsupported_numbers("2700 / 7000 = 0.3857", results, set(), None))

    def test_rounding_keeps_three_significant_digits(self):
        self.assertEqual(unsupported_numbers("1336.70", [Evidence("1336.703525")], set(), None), set())
        self.assertTrue(unsupported_numbers("Lab: 0.3, total 4.0", [Evidence("0.29"), Evidence("4.0")], set(), None))


if __name__ == "__main__":
    unittest.main()
