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

    def test_an_invented_container_root_means_this_workspace(self):
        result, _ = self.dispatch("query_csv", path="/workspace/sales.csv")
        self.assertEqual((result.ok, result.target_path), (True, "sales.csv"))
        result, effect = self.dispatch("write_file", path="/workspace/new.txt", content="x")
        self.assertFalse((self.root / "new.txt").exists())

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
