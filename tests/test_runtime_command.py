import unittest
from unittest.mock import Mock, patch

from raven.errors import RavenError
from raven.models.registry import ADVANCED_MODEL, DEFAULT_MODEL, ModelSettings
from raven.tui.app import Terminal
from raven.tui.selector import RuntimePicker


class RuntimeCommand(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.ui.peers.handles.return_value = False
        self.ui.peers.talking = None
        self.ui.chat.owner.command.return_value = None
        self.ui.chat.history.state.turns = []
        self.ui.chat.workspace_command.return_value = None
        self.manager = self.ui.chat.manager
        self.manager.settings = ModelSettings(DEFAULT_MODEL, reasoning="on")
        self.available = self.enterContext(patch("raven.tui.selector.kapitsa.offered", return_value=True))

    def test_menu_and_direct_switch_preserve_mode(self):
        self.assertTrue(Terminal.command(self.ui, "/runtime"))
        self.ui.apply_selection.assert_not_called()
        self.ui.picker.move(1)
        Terminal.select_model(self.ui)
        self.ui.apply_selection.assert_called_once_with(ModelSettings(DEFAULT_MODEL, "on", runtime="kapitsa"))
        self.assertTrue(Terminal.command(self.ui, "/runtime llama.cpp"))
        self.ui.apply_selection.assert_called_with(ModelSettings(DEFAULT_MODEL, "on", runtime="llama.cpp"))

    def test_reject_other_models_before_switch(self):
        for model in (ADVANCED_MODEL, "Other.gguf"):
            self.manager.settings = ModelSettings(model)
            for cmd in ("/runtime", "/runtime kapitsa", "/runtime llama.cpp"):
                self.assertTrue(Terminal.command(self.ui, cmd))
                self.assertIn("llama.cpp only", self.ui.notice.call_args.args[0])
        self.ui.apply_selection.assert_not_called()

    def test_missing_kapitsa_can_return_to_llama(self):
        self.available.return_value = False
        self.manager.settings = ModelSettings(DEFAULT_MODEL, runtime="kapitsa")
        picker = RuntimePicker(self.manager)
        self.assertEqual(picker.settings().runtime, "llama.cpp")
        with self.assertRaisesRegex(RavenError, "unavailable"):
            picker.settings("kapitsa")

    def test_invalid_or_incompatible_choice_keeps_settings(self):
        self.manager.settings = ModelSettings(DEFAULT_MODEL, "auto")
        for arg in ("kapitsa", "unknown"):
            self.assertTrue(Terminal.command(self.ui, "/runtime " + arg))
        self.ui.apply_selection.assert_not_called()

    def test_plain_prompt_cancel_and_direct_switch(self):
        from raven.tui.plain import _plain_loop
        self.ui.chat.owner.timer.return_value = (None, None)
        self.ui.peers.network = self.ui.peers.voice = None
        self.ui.peers.voice_problem.return_value = None
        self.manager.runtime = None
        self.manager.switch.return_value = (True, "Switched")
        commands = ["/runtime", "", "/runtime", "Kapitsa", "/runtime llama.cpp", "/exit"]
        with patch("builtins.input", side_effect=commands), patch("builtins.print"):
            self.assertEqual(_plain_loop(self.ui.chat, self.ui.peers, 1, "", None, "Test"), 0)
        self.assertEqual([c.args[0].runtime for c in self.manager.switch.call_args_list],
                         ["kapitsa", "llama.cpp"])
