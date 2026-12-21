"""A model's final sentence is not proof of an operation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from raven.agent import AuthorizationDecision, build_agent_session, format_committed_reply, run_agent_turn
from raven.engine.stream import ToolCall, _StreamOutcome


def call(name, **arguments):
    proposal = ToolCall("id", name, json.dumps(arguments))
    return _StreamOutcome("", "tool_calls", tool_calls=(proposal,))


class TurnEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.agent = build_agent_session(self.root)
        self.chunks = []
        self.events = []
        (self.root / "a.txt").write_text("Lantern")
        self.read = call("read_file", path="a.txt")
        self.extra = call("calculate", expression="3.7+0.3")

    def turn(self, prompt, *calls, text="Done.", approve=True):
        responses = iter([*calls, _StreamOutcome(text, "stop")])

        def stream(*args, on_text, **kwargs):
            result = next(responses)
            if on_text and result.text:
                on_text(result.text)
            return result

        with patch("raven.agent.loop._stream_completion", side_effect=stream) as generate:
            reply = run_agent_turn(1, "local", prompt, agent=self.agent, on_text=self.chunks.append,
                                   on_event=self.events.append, stop_on_denial=True,
                                   on_authorize=lambda _: AuthorizationDecision(approve))
        self.assertEqual(generate.call_count, len(calls) + int(approve))
        # The terminal shows Raven's status beside the answer. It is never streamed as model text.
        self.assertEqual("".join(self.chunks), reply.text)
        return reply

    def test_read_and_unnecessary_calculation_preserve_answer_and_failure(self):
        reply = self.turn("Read a.txt", self.read, self.extra, text="Lantern")
        self.assertEqual(reply.text, "Lantern")
        self.assertEqual(reply.check_outcome, "unverified")
        self.assertNotIn("Task incomplete", format_committed_reply(reply))
        self.assertIn("calculate", reply.verification_status)
        self.assertEqual([e.status for e in reply.effects], ["ok", "error"])
        self.assertIn("tool_error", [e.kind for e in self.events])

    def test_csv_result_survives_rejected_operands(self):
        (self.root / "x.csv").write_text("grams\n0.3\n3.7\n")
        query = call("query_csv", path="x.csv", view="SELECT SUM(grams) FROM data")
        reply = self.turn("Total grams in x.csv", query, self.extra, text="4.0")
        self.assertEqual(reply.effects[0].status, "ok")
        self.assertEqual(reply.text, "4.0")
        self.assertEqual(reply.check_outcome, "unverified")
        self.assertNotIn("Task incomplete", reply.verification_status)

    def test_no_current_operands_do_not_prove_task_failure(self):
        reply = self.turn("Add those earlier values", self.extra, text="4")
        self.assertEqual(reply.check_outcome, "unverified")
        self.assertIn("calculate", reply.verification_status)

    def test_creation_claim_requires_a_write(self):
        reply = self.turn("Create report.txt and note.txt", call("write_file", path="report.txt", content="ok"),
                          text="Created both files.")
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIn("note.txt", reply.text)
        self.assertEqual((self.root / "report.txt").read_text(), "ok")

    def test_missing_creation_is_not_streamed(self):
        reply = self.turn("Create report.txt", text="Created report.txt.")
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertNotIn("Created", reply.text)

    def test_wrong_copy_source_is_corrected_before_publication(self):
        (self.root / "aa.txt").write_text("wrong")
        reply = self.turn("Read a.txt and copy its content into b.txt.", call("read_file", path="aa.txt"),
                          self.read, call("write_file", path="b.txt", content="Lantern"))
        self.assertEqual(reply.effects[0].status, "rejected")
        self.assertEqual((self.root / "b.txt").read_text(), "Lantern")

    def test_answer_retry_cannot_overwrite_a_completed_action(self):
        write = call("write_file", path="report.txt", content="kept")
        overwrite = call("write_file", path="report.txt", content="lost", overwrite=True)
        prompts = [write, self.extra, _StreamOutcome("99", "stop"), overwrite]
        with patch("raven.agent.loop._stream_completion", side_effect=prompts) as stream:
            reply = run_agent_turn(1, "local", "Create report.txt and add 3.7 and 0.3", agent=self.agent,
                                   on_authorize=lambda _: AuthorizationDecision(True))
        self.assertEqual(stream.call_count, 4)
        self.assertEqual((self.root / "report.txt").read_text(), "kept")
        self.assertEqual(len(reply.effects), 2)
        self.assertEqual(reply.check_outcome, "incomplete")

    def test_valid_calculation(self):
        reply = self.turn("Add 3.7 and 0.3", self.extra, text="4")
        self.assertEqual((reply.text, reply.verification_status), ("4", ""))

    def test_failed_calculation_cannot_claim_success(self):
        reply = self.turn("Use the calculator for 7 minus 2", self.extra)
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertNotIn("Done.", format_committed_reply(reply))

    def test_successful_read_does_not_erase_failed_mutation(self):
        write = call("write_file", path="a.txt", content="replacement")
        reply = self.turn("Create a.txt and read it", write, self.read)
        self.assertEqual([e.status for e in reply.effects], ["error", "ok"])
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIn("write_file", reply.verification_status)
        self.assertNotIn("Done.", "".join(self.chunks) + format_committed_reply(reply))
        self.assertEqual((self.root / "a.txt").read_text(), "Lantern")

    def test_failed_read_is_not_cured_by_another_file(self):
        reply = self.turn("Read b.txt and a.txt", call("read_file", path="b.txt"), self.read)
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertNotIn("Done.", format_committed_reply(reply))

    def test_partial_read_cannot_claim_both_files(self):
        reply = self.turn("Read a.txt and b.txt", self.read, text="Both read.")
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertNotIn("Both read.", format_committed_reply(reply))

    def test_successful_exact_retry_resolves_only_its_own_failure(self):
        edit = call("edit_file", path="a.txt", old_text="Lantern", new_text="Lamp")
        reply = self.turn("Replace Lantern with Lamp in a.txt", edit, self.read, edit)
        self.assertEqual([e.status for e in reply.effects], ["error", "ok", "ok"])
        self.assertEqual((self.root / "a.txt").read_text(), "Lamp")
        self.assertEqual(reply.check_outcome, "")
        self.assertNotIn("unsuccessful", reply.verification_status)

    def test_failed_one_shot_operation_has_nonzero_exit_status(self):
        from contextlib import redirect_stdout
        import io
        from unittest.mock import Mock
        from raven.tui.plain import _run_turn
        with patch("raven.agent.loop._stream_completion", side_effect=[
                call("read_file", path="missing.txt"), _StreamOutcome("Done.", "stop")
        ]), redirect_stdout(io.StringIO()) as output:
            result = _run_turn(1, "alias", Mock(), "Read missing.txt", agent=self.agent)
        self.assertEqual(result, 1)
        self.assertNotIn("Done.", output.getvalue())
        self.assertIn("Task incomplete.", output.getvalue())

    def test_denial_after_read_ends_generation(self):
        reply = self.turn("Read a.txt and delete it", self.read, call("delete_file", path="a.txt"), approve=False)
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertTrue((self.root / "a.txt").exists())
        self.assertIn("Skipped", reply.text)

    def test_cancel_after_rejection_preserves_evidence_without_final_answer(self):
        stop = Event()
        with patch("raven.agent.loop._stream_completion", side_effect=[self.read, self.extra]):
            with self.assertRaises(KeyboardInterrupt):
                run_agent_turn(1, "local", "Read a.txt", agent=self.agent, cancel_event=stop,
                               on_text=self.chunks.append,
                               on_event=lambda event: stop.set() if event.kind == "tool_error" else None)
        self.assertEqual(self.chunks, [])
        self.assertEqual([e.status for e in self.agent.ledger.snapshot()], ["ok", "error"])
