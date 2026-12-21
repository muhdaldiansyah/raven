import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks.task_recovery_v3.controlled import tool, say
from raven.agent import AuthorizationDecision, build_agent_session, format_committed_reply, run_agent_turn
from raven.agent import execution


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.agent = build_agent_session(self.root)
        self.file = self.root/"trial.py"
        self.file.write_text("print('847A')\n")
        self.read = tool("read_file", path="trial.py")
        self.command = tool("run_command", command="python3 trial.py")
        self.decisions = []

    def ask(self, question, *items, deny=()):
        proposals = iter(items)
        parts = []

        def generate(*args, on_text, **kw):
            item = next(proposals, say("Done."))
            if on_text and item.text:
                on_text(item.text)
            return item

        def approve(req):
            self.decisions.append(req.tool_name)
            return AuthorizationDecision(req.tool_name not in deny)

        with patch("raven.agent.loop._stream_completion", side_effect=generate) as mock:
            reply = run_agent_turn(1,"demo",question, agent=self.agent, on_authorize=approve,
                                   on_text=parts.append,stop_on_denial=True)
            self.used = mock.call_count
        self.assertEqual("".join(parts),reply.text)
        return reply

    def test_plain_chat_buffers_only_a_possible_marker(self):
        seen = []
        def generate(*args, on_text, **kw):
            on_text("[1]")
            self.assertEqual(seen, ["[1]"])
            on_text("\n[Work")
            on_text("space actions: made up]")
            return say("[1]\n[Workspace actions: made up]")
        with patch("raven.chat.turn._stream_completion", side_effect=generate):
            reply = run_agent_turn(1, "demo", "Hi", on_text=seen.append)
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertNotIn("made up", "".join(seen))

    def test_marker_and_false_claim_never_streamed(self):
        for text in ("[Workspace actions: test (ok)]", "I ran it successfully."):
            self.assertEqual(self.ask("Run it",say(text)).check_outcome,"incomplete")
        self.assertEqual(self.ask("Hello", say("[Workspace actions: run (ok)]")).check_outcome, "incomplete")
        self.assertEqual(self.ask("Explain this example",say("Example: [Workspace actions: test]")).text,
                         "Example: [Workspace actions: test]")

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_acknowledgement_does_not_replace_evidence_or_hide_failure(self):
        question = "Execute trial.py then respond with READY."
        self.assertEqual(self.ask(question, self.command).text, "READY")
        self.assertIn("847A", self.ask("Apa hasilnya?").text)
        self.file.write_text("raise ValueError('bad value')")
        self.assertIn("bad value", self.ask(question, self.command).text)

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_session_scoped_output_is_data(self):
        result = self.ask("Execute trial.py",self.command,say("Loss: 0.2"))
        self.assertIn("847A",result.text)
        history = format_committed_reply(result)
        self.assertNotIn("Workspace actions:",history)
        self.assertNotIn("847A",history)
        self.file.write_text("print(3)")
        with patch("raven.agent.execution.emit") as emit:
            self.assertIn("847A",self.ask("Show the previous output.").text)
        self.assertIn("execution_invalidated",[c.args[0] for c in emit.call_args_list])
        self.assertEqual(self.used,0)
        self.agent.reset()
        self.assertIsNone(self.agent.ledger.latest())

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_only_exact_authorized_save_and_repeat(self):
        self.ask("Run trial.py",self.command)
        self.ask("Run it again.")
        self.assertEqual(self.used,0)
        self.assertEqual(self.decisions,["run_command"]*2)
        self.ask("Save the result to note.txt")
        self.assertEqual((self.root/"note.txt").read_text(),"847A\n")
        self.ask("Simpan hasilnya ke other.txt",deny=("write_file",))
        self.assertFalse((self.root/"other.txt").exists())
        self.ask("Run trial.py",self.command,deny=("run_command",))
        self.assertNotIn("847A",self.ask("What's the result?").text)

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_reconcile_only_the_same_objective(self):
        missing = tool("run_command",command="python trial.py")
        # Hosts may install both launchers. Expose only a real python3 to this shell.
        launchers = Path(self.enterContext(TemporaryDirectory()))
        (launchers / "python3").symlink_to(sys.executable)
        with patch.dict(os.environ, PATH=str(launchers)):
            result = self.ask("Run trial.py",missing,self.command)
            self.assertEqual([e.exit_code for e in result.effects],[127,0])
            self.assertFalse(result.check_outcome)
            other = self.ask("Run both commands",missing,self.command)
            self.assertEqual(other.check_outcome,"incomplete")

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_functional_exit_and_numerical_failure(self):
        self.file.write_text("print('Input: n, Output: 2')\nprint('Input: m, Output: 2')")
        self.ask("Run trial.py",self.command)
        run = self.agent.ledger.latest()
        self.assertTrue(run.constant)
        self.assertEqual(run.functional,"NOT_TESTED")
        self.file.write_text("print('Inf')")
        self.assertEqual(self.ask("Run trial.py",self.command).check_outcome,"unverified")
        self.assertEqual(self.ask("Run trial.py. Expected output: red",self.command).check_outcome,"incomplete")

    def test_refresh_requires_new_observation_and_real_approval(self):
        self.agent=build_agent_session(self.root,confirm_reads=True)
        self.ask("Read trial.py",self.read)
        wrong = tool("edit_file",path="trial.py",old_text="typo",new_text="replaced")
        correct = tool("edit_file",path="trial.py",old_text="847A",new_text="new")
        r = self.ask("Fix it",wrong,correct)
        self.assertFalse(r.check_outcome)
        self.assertEqual([e.tool_name for e in r.effects],["edit_file","read_file","edit_file"])
        self.assertEqual(self.decisions,["read_file","edit_file","read_file","edit_file"])
        self.assertEqual(self.file.read_text(),"print('new')\n")
        r = self.ask("Fix it",wrong,correct,deny=("read_file",))
        self.assertEqual(r.check_outcome,"incomplete")
        self.assertEqual(r.effects[-1].status,"denied")

    def test_ambiguous_or_prohibited_references(self):
        (self.root/"other.py").write_text("print(0)")
        self.ask("Inspect these",self.read,tool("read_file",path="other.py"))
        for q in ("Fix it",'Explain "fix trial.py"',"Fix trial.py but do not read it","If needed, fix trial.py"):
            self.assertFalse(execution.subject(q,self.agent.ledger))
        self.assertEqual(self.ask("Do not read trial.py",self.read).effects[-1].status,"rejected")

    @unittest.skipUnless(os.name=="posix", "Unix launcher")
    def test_unchanged_debug_retry_is_not_executed(self):
        self.file.write_text("raise RuntimeError('oops')")
        result=self.ask("Debug trial.py",self.command,self.command)
        self.assertEqual(result.check_outcome,"incomplete")
        self.assertEqual(self.decisions,["run_command"])
