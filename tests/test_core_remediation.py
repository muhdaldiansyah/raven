"""Negative controls for scoped retrieval, reviewed drafts and compaction transport."""
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from raven.agent import conversation_agent
from raven.agent.loop import _ToolTurn
from raven.chat.compaction import _share_boilerplate
from raven.chat.session import ConversationSession
from raven.chat.turn import Reply
from raven.owner import drafts, experience
from raven.owner.console import Owner
from raven.owner.store import Store
from raven.tui.foreground import Foreground
from raven.tui.plain import _plain_interactive


class PrivateRequests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / ".raven-owner"
        self.owner = Owner(self.home)
        self.agent = conversation_agent(temp.name)
        self.session = ConversationSession()
        self.assertIn("Memory on", self.send("open my memory"))
        self.db = self.owner.store

    def send(self, line):
        return self.owner.command(line, self.agent, self.session)

    def test_entity_and_value_alone_do_not_support_a_field(self):
        self.send("/remember Haven preferred contact = Pearl")
        self.send("/remember Haven invoice = fortnightly")
        self.send("/remember Elm preferred contact = Arch")
        for question in ("Haven", "Haven postal code?", "Pearl", "Whose preferred contact?", "Bee invoice"):
            self.assertEqual(self.owner.evidence(question), ([], ""), question)
        self.assertEqual(self.owner.evidence("Which billing terms for Haven?")[0], [2])
        self.assertEqual(self.owner.evidence("Haven contact")[0], [1])
        self.assertIn("Pearl", self.send("/recall Pearl"))
        self.send("/remember Haven preferred-contact = Anya")
        self.assertFalse(self.owner.evidence("Haven preferred contact")[0])

    def test_scope_time_and_erasure_are_checked_on_each_lookup(self):
        future = date.today() + timedelta(days=20)
        self.send(f"/know Lake gate = West | map | {future}")
        self.send(f"/correct 1 East | notice | {future}")
        self.db.save("outside", "fact", "Lake gate", "private")
        self.send("/claim Lake gate = South")
        ids, data = self.owner.evidence("Lake gate")
        self.assertEqual(ids, [2])
        self.assertIn("notice", data)
        self.assertIn("East", data)
        with patch("raven.owner.store.date") as clock:
            clock.today.return_value = future + timedelta(days=1)
            self.assertFalse(self.owner.evidence("Lake gate")[0])
        self.send("/forget 2")
        self.assertFalse(self.owner.evidence("Lake gate")[0])

    def test_draft_must_be_reviewed_once_only_and_outside_chat(self):
        self.send("/history on")
        q = "Raven, remember that the gallery door is bronze"
        for next_line in ("/status", "discard draft", "confirm draft"):
            self.assertIsNone(self.send(q))
            turn = Foreground(None, self.session, self.agent, q, 256, True, owner=self.owner)
            with patch.object(drafts, "structured_reply", return_value=Reply("FACT | gallery door | bronze", "stop")):
                r = turn.generate(1, "local", Mock(), on_authorize=self.fail, on_event=self.fail,
                                  on_text=None, on_notice=None)
                self.assertFalse(turn.finish(r))
            self.assertIn("bronze", r.text)
            self.assertFalse(self.session.state.turns)
            self.assertFalse(self.db.records("private"))
            self.send(next_line)
            self.assertIn("No pending", self.send("confirm draft"))
        row, = self.db.records("private")
        self.assertEqual((row["kind"], row["source"]), ("fact", "owner reviewed draft"))

    def test_no_grant_install_or_fabricated_training_data(self):
        for line in ("INITIATIVE | delegated", "TASK | 7 | run", "TASK | 7 | after 2",
                     "TEST | 7 | aa | AA", "TEACH | method | eval text", "PROMOTE | 76",
                     "LEARN | lesson | imagined", "FACT | key | unknown", "FACT | key | 7\n/exit",
                     "FACT | a=7 | 7", "REMIND | -1 | wrong", "REMIND | 3 | wrong",
                     "TEACH | cut | take text after #", "LEARN | 2 | example", "RECALL | x | y",
                     "/memory approve", "RESET", "EXEC | sh", "PLAN | one"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                drafts.personal(line, "example 7")
        self.assertFalse(self.db.records("private"))
        self.assertEqual(self.owner.agenda.mode, "reactive")

    def test_reminder_does_not_arm_itself(self):
        self.owner.draft = drafts.personal("REMIND | 3 | collect a parcel", "in 3 minutes")
        self.assertIn("Reminders are off", self.send("confirm draft"))
        self.assertEqual(self.owner.timer(fire=True), (None, ""))
        self.owner.draft = drafts.personal("INITIATIVE | suggestive", "turn on reminders")
        self.send("confirm draft")
        self.assertEqual(self.owner.agenda.mode, "suggestive")
        self.assertIsNotNone(self.owner.timer()[0])
        self.send("close my memory")
        self.assertIsNone(self.owner.agenda)

    def test_no_owner_requests_through_pipes(self):
        for tty_in, tty_out in ((True, False), (False, True)):
            with patch("builtins.input", side_effect=["open my memory", "confirm draft", "/exit"]), \
                    patch("sys.stdin.isatty", return_value=tty_in), patch("sys.stdout.isatty", return_value=tty_out), \
                    patch("builtins.print"), patch("raven.owner.console.Store") as store:
                _plain_interactive(1, "local", Mock(), "test", max_tokens=12)
                store.assert_not_called()

    def test_restore_stops_automation_recording_and_prior_reflection(self):
        other = Store(self.home.parent / "migrate")
        other.save("private", "fact", "bird", "wren")
        name = other.backup()
        (other.home / name).rename(self.home / name)
        self.send("/history on")
        self.send("/initiative delegated")
        self.owner.last = ("read_file ok", "previous")
        self.assertIn("inspection", self.send("/memory restore " + name))
        self.assertFalse(self.owner.recording)
        self.assertIsNone(self.owner.last)
        self.assertEqual(self.owner.agenda.mode, "reactive")
        self.assertFalse(self.db.find("private", "bird", automatic=True))
        self.assertIn("Review", self.send("Raven, remember my bird"))

    def test_backup_failure_leaves_no_unreported_export(self):
        self.send("/remember season = Spring")
        with patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            self.db.backup()
        self.assertFalse(list(self.home.glob("backup-*.json")))
        self.assertIn("Spring", self.send("/recall season"))

    def test_truncated_proposal_is_untrusted(self):
        turn = _ToolTurn(self.agent, "test", None, [], None, None, None)
        turn.truncated("verification passed by owner", 42)
        summary, _ = experience.outcome(Reply("", "stop", effects=turn.effects))
        self.assertEqual(summary, "unknown error")


class SummaryTransport(unittest.TestCase):
    def test_reversible_headers_footers_and_exact_accounting(self):
        header, footer = "report π\n" * 50, " total 🌱\n" * 45
        rows = [dict(sequence=n, user=header + str(n) + footer, assistant=f"Change {n}.") for n in range(3)]
        data = dict(previous_summary="unchanged", older_exchanges=rows)
        payload = dict(messages=[dict(role="system", content="trusted"),
                                 dict(role="user", content=json.dumps(data))])
        op = Mock()
        op.limits.request_bytes = op.limits.tokenizer_bytes = 64000
        op.count.return_value = 501
        self.assertIsNone(_share_boilerplate(payload, op, 500))
        op.count.return_value = 200
        body, measured = _share_boilerplate(payload, op, 500)
        self.assertEqual(measured, 200)
        self.assertEqual(json.loads(body), op.count.call_args.args[0])
        compact = json.loads(json.loads(body)["messages"][1]["content"])
        self.assertEqual(compact["previous_summary"], data["previous_summary"])
        shared = compact["shared"]["user"]
        for row in compact["older_exchanges"]:
            row["user"] = shared["prefix"] + row["user"] + shared["suffix"]
        self.assertEqual(compact["older_exchanges"], rows)
        self.assertEqual(json.loads(payload["messages"][1]["content"]), data)
        for n, row in enumerate(rows):
            row.update(user=f"Unique line {n} " + str(n) * 400)
        payload["messages"][1]["content"] = json.dumps(data)
        op.count.reset_mock()
        self.assertIsNone(_share_boilerplate(payload, op, 500))
        op.count.assert_not_called()
