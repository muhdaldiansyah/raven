import subprocess
import unittest
from unittest.mock import Mock, call, patch

import run


class LauncherTests(unittest.TestCase):
    def test_readiness_waits_for_the_launched_model(self):
        child = Mock()
        child.poll.return_value = None
        responses = [
            {"status": "ok"}, {"data": [{"id": "different-server"}]},
            {"status": "ok"}, {"data": [{"id": "raven-session"}]},
        ]
        with patch("run._get", side_effect=responses) as get, patch("run.time.sleep"):
            run._wait_ready(child, 8000, "raven-session")
        self.assertEqual(get.call_args_list, [call(8000, "/health"), call(8000, "/v1/models")] * 2)

    def test_exited_child_prevents_endpoint_admission(self):
        child = Mock()
        child.poll.return_value = 7
        with patch("run._get") as get:
            with self.assertRaisesRegex(RuntimeError, "exited with code 7"):
                run._wait_ready(child, 8000, "raven-session")
        get.assert_not_called()

    def test_shutdown_escalates_if_the_launched_process_does_not_exit(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("llama-server", 4), -9]

        run._stop(child)

        self.assertEqual(child.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=4),
                                           call.kill(), call.wait()])

    def test_interactive_prompts_delegate_to_raven_one_at_a_time(self):
        child = Mock()
        child.poll.return_value = None
        with (patch("builtins.input", side_effect=["First question", "Second question", "/quit"]),
              patch("run.raven_main", return_value=0) as cli, patch("run.sys.stderr")):
            status = run._run_prompts(child, 8000, "raven-session", None)

        args = ["--endpoint", "http://127.0.0.1:8000/v1/chat/completions", "--model", "raven-session", "--"]
        self.assertEqual(status, 0)
        self.assertEqual(cli.call_args_list, [call([*args, "First question"]), call([*args, "Second question"])])
