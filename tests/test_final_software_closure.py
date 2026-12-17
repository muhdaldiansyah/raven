"""Targeted final closure controls; never start an actual model."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import unittest
from unittest.mock import Mock, patch

from raven.cli import main
from raven import app
from raven.engine.server import RunningServer
from raven.engine import control, profiles
from raven.chat import turn
from raven.chat.session import CONTEXT_MARGIN


class OrdinaryReferenceClosureTests(unittest.TestCase):
    def test_currency_conversion_does_not_select_exchange(self):
        from raven.chat.recovery import build_query
        for prompt in ("Exchange 100 USD to MYR", "Exchange 25.50 USD into MYR"):
            self.assertEqual(build_query(prompt).ids, ())
            self.assertFalse(build_query(prompt).invalid_reference)
        self.assertEqual(build_query("Show exchange #100").ids, (100,))
        self.assertEqual(build_query("Show exchange 100").ids, (100,))


class StatelessCapacityClosureTests(unittest.TestCase):
    def invoke(self, profile, document, *, max_tokens=2048, count=10):
        child = Mock()
        child.poll.return_value = None
        @contextmanager
        def runtime(**kwargs):
            yield RunningServer((1234, "alias", child, "fake"), profile)
        with patch.object(app, "managed_server", runtime), patch.object(app, "prepare"), \
                patch.object(control, "_http_get_json", return_value=document), \
                patch.object(turn, "_count_context_tokens", return_value=count) as counter, \
                patch.object(turn, "_stream_completion", return_value=Mock(
                    finish="stop", text="OK", input_tokens=count, output_tokens=1, decode_tps=None)) as send, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            status = main(["--max-tokens", str(max_tokens), "Hello"])
        return status, counter, send

    def test_missing_or_malformed_nondefault_capacity_does_not_dispatch(self):
        for profile in (profiles.GENERIC, profiles.QWEN4_SSD):
            for doc in ((404, {}), (200, []), (200, {}), (200, {"default_generation_settings": {"n_ctx": "8192"}}),
                        (200, {"default_generation_settings": {"n_ctx": 1}})):
                with self.subTest(profile=profile.name, doc=doc):
                    status, count, send = self.invoke(profile, doc)
                    self.assertEqual(status, 1)
                    count.assert_not_called()
                    send.assert_not_called()

    def test_authoritative_custom_capacity_controls_exact_boundary(self):
        doc = (200, {"default_generation_settings": {"n_ctx": 1024}})
        for tokens, expected in ((512-CONTEXT_MARGIN, 0), (513-CONTEXT_MARGIN, 1)):
            status, count, send = self.invoke(profiles.GENERIC, doc, max_tokens=4096, count=tokens)
            self.assertEqual(status, expected)
            self.assertTrue(count.called)
            if expected:
                send.assert_not_called()
            else:
                self.assertEqual(send.call_args.args[2]["max_tokens"], 512)

    def test_default_retains_verified_startup_capacity(self):
        status, count, send = self.invoke(profiles.DEFAULT_BASE, (404, {}))
        self.assertEqual(status, 0)
        count.assert_called()
        send.assert_called_once()
        status, _, send = self.invoke(profiles.DEFAULT_BASE, (200, {"default_generation_settings": {"n_ctx": 8192}}))
        self.assertEqual(status, 1)
        send.assert_not_called()
