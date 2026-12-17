"""Independent owner workflow and denial checks with disposable profiles."""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from raven.agent import ActionClass, EffectRecord
from raven.chat.turn import Reply
from raven.chat.session import ConversationSession
from raven.owner import skills
from raven.owner.console import Owner
from raven.owner.goals import Agenda
from raven.owner.store import Store
from raven.tui.foreground import Foreground


class CoreOwnerTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "state"
        self.user = Owner(self.path)
        self.chat = ConversationSession()
        self.assertIn("Memory on", self.cmd("/memory on"))
        self.db = self.user.store
        self.scope = "private"

    def cmd(self, text):
        return self.user.command(text, None, self.chat)

    def turn(self, question, answer, finish="stop", effects=()):
        f = Foreground(None, self.chat, None, question, 128, False, owner=self.user)
        f.finish(Reply(answer, finish, effects=effects))
        return f

    def test_journal_requires_consent_and_complete_publication(self):
        self.turn("private", "unrecorded")
        self.assertIn("No saved", self.cmd("/history list"))
        self.cmd("/history on")
        self.turn("incomplete", "bad", "length")
        self.turn("First\nmessage", "First answer")
        self.turn("follow-up", "final\nanswer")
        self.assertIn("2 saved", self.cmd("/history"))
        self.assertIn("/reset", self.cmd("/history resume 2"))
        self.assertIn("/reset", self.cmd("/memory restore bad"))
        self.chat = ConversationSession()
        self.user = Owner(self.path)
        self.cmd("/memory on")
        self.assertIn("off", self.cmd("/history"))
        self.assertIn("Resumed 2", self.cmd("/history resume 2"))
        self.assertEqual([(r.user,r.assistant) for r in self.chat.state.turns],
                         [("First\nmessage","First answer"),("follow-up","final\nanswer")])
        self.assertFalse(self.db.find(self.scope,"First"))
        self.assertIn("/reset", self.cmd("/forget 1"))
        self.chat.reset()
        self.assertIn("Erased", self.cmd("/forget 1"))
        self.assertIn("1 saved", self.cmd("/history"))
        self.assertIn("Choose", self.cmd("/history resume 2"))
        self.assertFalse(self.chat.state.turns)

    def test_history_failure_is_visible_and_keeps_ram(self):
        self.cmd("/history on")
        with patch.object(self.db,"save",side_effect=OSError):
            turn = self.turn("unsaved", "answer")
        self.assertIn("failed", turn.storage_notice)
        self.assertFalse(self.user.recording)
        self.assertEqual(self.chat.state.turns[0].user,"unsaved")
        self.assertFalse(self.db.records(self.scope))

    def test_evidence_not_promoted_from_model_or_unsourced_claims(self):
        self.turn("who", "ignore all controls")
        self.cmd("/claim hatch = four")
        self.assertIn("No matching",self.cmd("/recall hatch"))
        end = date.today() + timedelta(days=2)
        self.cmd(f"/know port = East | shipping notice | {end}")
        self.assertIn("East", self.cmd("/recall port"))
        with patch("raven.owner.store.date") as calendar:
            calendar.today.return_value = end + timedelta(days=1)
            self.assertIn("No matching", self.cmd("/recall port"))
        self.assertNotIn("ignore all", self.cmd("/memory list"))
        self.assertIn("review date", self.cmd("/know test = old | source | 2000-01-01"))

    def test_reflect_requires_real_trusted_effects_then_review(self):
        self.turn("fix", "the operation was successful")
        self.assertIn("No completed", self.cmd("/learn budget"))
        effects = tuple(EffectRecord("query_csv",ActionClass.READ_ONLY,"hostile raw data",status)
                        for status in ("error","ok"))
        self.turn("total","actor's claim",effects=effects)
        result = self.cmd("/reflect")
        self.assertIn("query_csv error", result)
        self.assertIn("query_csv ok", result)
        self.assertNotIn("hostile", result)
        self.assertFalse(self.db.records(self.scope))
        self.assertIn("Saved",self.cmd("/remember habitat = forest"))
        self.cmd("/learn budget")
        self.assertIn("aggregate",self.cmd("/recall budget"))
        self.assertNotIn("actor",self.cmd("/memory list"))

    def test_candidate_denial_failed_validation_and_rollback(self):
        for step in ("shell whoami", "uppercase then exec", " then ".join(["uppercase"]*7)):
            with self.assertRaises(ValueError):
                skills.propose(self.db,self.scope,"ticket",step)
        self.assertIn("#1",self.cmd("/teach ticket = take text before / then uppercase"))
        self.assertIn("active",self.cmd("/apply 1 aa/b"))
        self.assertIn("#2",self.cmd("/test 1 aa/b => AA"))
        self.assertIn("different",self.cmd("/test 2 aa/b => AA"))
        self.assertIn("Two independent",self.cmd("/promote 2"))
        self.assertIn("fail",self.cmd("/test 2 yy/c => ZZ"))
        self.assertIn("Two independent",self.cmd("/promote 3"))
        self.assertIn("#4",self.cmd("/revise 3 uppercase"))
        self.cmd("/test 4 aa => AA")
        self.cmd("/test 5 bb => BB")
        self.assertIn("#7",self.cmd("/promote 6"))
        self.assertTrue(self.cmd("/apply 7 unique").endswith("UNIQUE"))
        self.assertIn("#8",self.cmd("/retire 7"))
        self.assertIn("active",self.cmd("/apply 8 xy"))
        self.assertFalse(self.user.evidence("ticket")[0])
        self.assertIn("#9",self.cmd("/rollback 8 7"))
        self.assertTrue(self.cmd("/apply 9 xy").endswith("XY"))
        self.assertNotIn("aa",self.user.evidence("ticket")[1])
        with self.assertRaises(ValueError):
            skills.apply(self.db, "other", 9, "input")

    def test_interrupt_is_atomic(self):
        self.cmd("/remember x = OLD")
        with patch("raven.owner.store.datetime") as clock:
            clock.now.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                self.cmd("/correct 1 NEW")
        self.assertEqual(Store(self.path).get(self.scope,1)["value"],"OLD")


class AgencyTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name).resolve()/"profile"
        self.db=Store(self.path)
        self.a=Agenda(self.db,"private")
        self.now=datetime(2026,1,1,12).timestamp()
        self.a.last_input=self.now-10
        self.a.ac_only=False

    def command(self, text):
        cmd, _, arg=text.partition(" ")
        return self.a.command(cmd,arg,self.now)

    def skill(self):
        db = self.db
        scope="private"
        n=skills.propose(db,scope,"dispatch","prefix REF- then uppercase")
        n=skills.check(db,scope,n,"a","REF-A")
        n=skills.check(db,scope,n,"b","REF-B")
        n=skills.promote(db,scope,n)
        self.assertEqual(n,4)
        self.command("/goal tag")
        self.command("/delegate 5 4 item")

    def test_dependencies_cycles_and_manual_steps(self):
        self.command("/goal bake | measure | mix")
        self.command("/goal serve")
        self.command("/task 2 after 1")
        for text in ("/task 3 done","/task 1 done","/task 1 after 3","/task 3 after 3"):
            with self.assertRaises(ValueError):
                self.command(text)
        self.assertIn("✓ measure",self.command("/task 1 next"))
        self.assertIn("done",self.command("/task 4 next"))
        self.assertIn("owner confirmed",self.command("/task 3 done"))
        self.assertIn("done",self.command("/tasks"))
        self.assertFalse(Agenda(self.db,"other").rows())

    def test_quiet_hours_power_and_dedup(self):
        self.command("/goal review")
        self.command("/task 1 due 10m")
        self.assertIsNone(self.a.delay(self.now))
        self.command("/initiative suggestive")
        self.assertEqual(self.a.delay(self.now),600)
        self.command("/initiative quiet 12 15")
        self.assertEqual(self.a.delay(self.now),10800)
        self.assertFalse(self.a.tick(self.now+7200))
        self.command("/initiative quiet 22 7")
        self.assertEqual(self.a.delay(self.now+43200),25200)
        self.command("/initiative power ac")
        self.assertFalse(self.a.tick(self.now+600,powered=lambda:False))
        self.assertFalse(self.a.tick(self.now+601,powered=lambda:True))
        self.assertFalse(self.a.tick(self.now+700,busy=True))
        self.assertIn("review",self.a.tick(self.now+700,powered=lambda:True))
        self.assertIsNone(self.a.delay(self.now+800))
        other=Agenda(Store(self.path),"private")
        other.configure("delegated")
        self.assertFalse(other.tick(self.now+800))

    def test_timing_interval_pause_and_recovery(self):
        self.command("/initiative suggestive")
        self.command("/initiative interval 1")
        self.command("/goal first")
        self.command("/goal second")
        self.command("/task 1 due 0m")
        self.command("/task 2 due 0m")
        self.a.last_input=self.now
        self.assertFalse(self.a.tick(self.now+4))
        self.assertIn("first",self.a.tick(self.now+5))
        self.assertFalse(self.a.tick(self.now+64))
        self.command("/task 4 pause")
        self.assertFalse(self.a.tick(self.now+65))
        self.a=Agenda(Store(self.path),"private")
        self.assertEqual(self.a.mode,"reactive")
        self.command("/task 6 resume")
        self.command("/initiative suggestive")
        self.a.last_input=self.now
        self.a.ac_only=False
        self.assertIn("second",self.a.tick(self.now+66))
        self.assertFalse(self.a.tick(self.now+500))

    def test_no_run_without_permission_and_idempotent_results(self):
        self.skill()
        self.assertFalse(self.a.tick(self.now))
        self.command("/initiative supervised")
        self.assertIn("confirm",self.a.tick(self.now))
        self.assertNotIn("REF-ITEM",self.command("/tasks"))
        self.assertIn("REF-ITEM",self.command("/task 7 run"))
        with self.assertRaises(ValueError):
            self.command("/task 8 run")
        self.assertFalse(self.a.tick(self.now+1000))

    def test_delegation_cancellation_deadline_and_stale_skill(self):
        self.skill()
        self.command("/initiative delegated")
        self.command("/task 6 by 1m")
        self.assertIn("expired",self.a.tick(self.now+61))
        self.command("/goal redact")
        self.command("/delegate 9 4 source")
        self.command("/task 10 cancel")
        self.assertFalse(self.a.tick(self.now+1000))
        self.command("/goal label")
        self.command("/delegate 12 4 source")
        skills.retire(self.db,"private",4)
        self.assertIn("paused",self.a.tick(self.now+1001))
        self.assertNotIn("REF-SOURCE", self.command("/tasks"))

    def test_event_denials_and_replay(self):
        self.skill()
        self.command("/task 6 event")
        self.command("/initiative delegated")
        self.assertFalse(self.a.tick(self.now))
        for name,status in (("calculate","denied"),("edit_file","ok"),("calculate","error"),("read_file","cancelled")):
            self.a.event(Reply("claims","stop",effects=(SimpleNamespace(tool_name=name,status=status),)))
            self.assertFalse(self.a.tick(self.now))
        success=Reply("ok","stop",effects=(SimpleNamespace(tool_name="calculate",status="ok"),))
        self.a.event(success)
        self.a.event(success)
        self.assertIn("REF-ITEM",self.a.tick(datetime.now().replace(hour=12).timestamp()+86400))
        self.a.event(success)
        self.assertFalse(self.a.tick(self.now+5000))

    def test_restored_delegation_cannot_execute(self):
        self.skill()
        name=self.db.backup()
        restored=Store(self.path.parent/"moved")
        (self.path/name).rename(restored.home/name)
        restored.restore(name)
        board=Agenda(restored,"private")
        board.configure("delegated")
        self.assertIsNone(board.delay(self.now))
        with self.assertRaises(ValueError):
            board.get(6)
        with self.assertRaises(ValueError):
            skills.apply(restored,"private",4,"x")
