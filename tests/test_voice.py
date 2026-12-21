"""Offline voice terminal controls without optional audio packages."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory

from raven import cli, voice


class VoiceTests(unittest.TestCase):
    def test_opt_in(self):
        with patch.object(voice, "launch", return_value=7) as launch:
            self.assertEqual(cli.main(["voice", "--max-tokens", "128"]), 7)
            launch.assert_called_once_with(["--max-tokens", "128"])

    def test_missing_checkout_does_not_modify_imports(self):
        before = sys.path.copy()
        with TemporaryDirectory() as directory, self.assertRaises(ValueError):
            voice._load(Path(directory))
        self.assertEqual(before, sys.path)

    def test_piped_approval_rejected(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch("sys.stderr"), \
                patch.object(voice, "_load") as load, self.assertRaises(SystemExit) as error:
            voice.launch(["--voicelab", "."])
        self.assertEqual(error.exception.code, 2)
        load.assert_not_called()

    def test_mixed_turns_and_rejection(self):
        class Rejected(RuntimeError):
            pass

        adapter, owner = Mock(), Mock(max_tokens=128)
        from contextlib import nullcontext
        active = Mock(turn=0)
        adapter.PushToTalk.return_value = nullcontext(active)
        adapter.run_turn.return_value = {"outcome": "completed"}
        accepted = []

        def capture(approve):
            active.turn += 1
            if not approve("hello"):
                raise Rejected("declined")
            accepted.append(active.turn)
            return "completed"

        active.listen_once.side_effect = capture
        with patch.dict(sys.modules, {"llm": Mock(TurnRejected=Rejected)}), \
                patch("builtins.input", side_effect=["", "", "", "yes", "typed", "/reset", "/quit"]), \
                patch("builtins.print"):
            self.assertEqual(voice._loop(owner, adapter, {}), 0)
        self.assertEqual(accepted, [2])
        adapter.run_turn.assert_called_once_with(active.chat, active.voice, 3, "typed", 128)
        owner.reset.assert_called_once_with()
