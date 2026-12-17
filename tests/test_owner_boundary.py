import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from raven.agent import build_agent_session, Workspace
from raven.chat.session import ConversationSession
from raven.errors import RavenError


class BoundaryTests(unittest.TestCase):
    def test_static_interface_switch(self):
        chat = ConversationSession()
        pending = chat.begin()
        with self.assertRaises(RavenError):
            chat.set_system_instructions('Speak briefly.')
        self.assertIs(pending, chat.pending)
        self.assertTrue(chat.commit(pending, "Question", "Answer", finish="stop"))
        state = chat.state
        for bad in (None, "invalid\x00", "é" * 2049):
            with self.assertRaises(ValueError):
                chat.set_system_instructions(bad)
        for instructions in ("Speak briefly.", ""):
            chat.set_system_instructions(instructions)
            self.assertIs(chat.state.turns, state.turns)
            self.assertEqual(chat.state.system_instructions, instructions)
            self.assertIsNone(chat.last_usage)
        self.assertEqual(chat.state.context_revision, state.context_revision + 2)

    def test_processes_require_approval_even_with_standing_reads(self):
        with TemporaryDirectory() as d:
            agent = build_agent_session(d)
            for command in ("pwd", "git status", "ls -la", "head -n 5 project.txt"):
                result, effect = agent.registry.dispatch("run_command", json.dumps({"command": command}))
                self.assertFalse(result.ok)
                self.assertEqual(effect.status, "denied")

    def test_owner_area_excluded(self):
        with TemporaryDirectory() as d:
            w = Workspace(d)
            private = Path(d, ".Raven-Owner")
            private.mkdir()
            (private / 'notes.txt').write_text('private data')
            (Path(d) / 'link').symlink_to(private)
            with self.assertRaises(ValueError):
                Workspace(private)
            for folder in ('link', private.name):
                with self.assertRaises(ValueError):
                    w.resolve_path(folder + '/notes.txt')
            self.assertNotIn("notes.txt", w.list_files().output)
            self.assertNotIn("private data", w.search_files(query="private").output)

    def test_equivalent_interleaved_failures_stop_until_progress(self):
        from raven.agent.loop import _ToolTurn
        from raven.agent import ToolResult
        from types import SimpleNamespace
        with TemporaryDirectory() as d:
            turn = _ToolTurn(build_agent_session(d), "", None, [], None, None, None)
            def observe(expr, ok=False):
                call = SimpleNamespace(name="calculate", arguments=json.dumps({"expression": expr}))
                turn.observe_progress(call, ToolResult(ok, ""))
            observe("8 + 3")
            observe("5 + 1", True)
            observe("8 + 3")
            observe("8 - 3")
            self.assertFalse(turn.force_final)
            observe("8+3")
            self.assertTrue(turn.force_final)
