import threading
import unittest
from unittest.mock import Mock, patch

from raven.chat import output_limit, turn
from raven.chat.session import SessionState
from raven.engine import control, reasoning, stream
from raven.errors import RavenError
from raven.tui.foreground import InteractiveSession
from test_runtime_metrics import _Response, _delta, _finish


class ReasoningTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(reasoning.ACTIVE, {42: "m"}))

    def test_default_tracks_switch_and_explicit_ceiling(self):
        manager = Mock(runtime=(42, "m", None, "Qwen"))
        chat = InteractiveSession(manager, None, None)
        self.assertEqual(chat.max_tokens, 4096)
        self.assertEqual(output_limit(42, 2048), 2048)
        manager.runtime = (43, "other", None, "Qwen4")
        self.assertEqual(chat.max_tokens, 2048)

    def test_llama_native_budget_only_for_selected_runtime(self):
        for port, budget in [(42, 3712), (43, None)]:
            with patch.object(stream, "encode_request", side_effect=RavenError("captured")) as encode:
                with self.assertRaisesRegex(RavenError, "captured"):
                    stream._stream_completion(port, "m", {"max_tokens": 4096, "tool_choice": "auto"})
                self.assertEqual(encode.call_args.args[0].get("reasoning_budget_tokens"), budget)

    def test_recover_only_hidden_exhaustion_or_exact_repetition(self):
        seen = []
        def decode(chunks):
            return stream._decode_response(_Response(chunks), "m", False, threading.Event(), seen.append,
                                           guard_thinking=True)
        with self.assertRaises(reasoning.ThinkingStopped) as exc:
            decode([_delta(content=" "), _delta(reasoning_content="a"),
                    _finish("length", usage={"completion_tokens": 192}), b"[DONE]"])
        self.assertEqual(exc.exception.tokens, 192)
        repeat = _delta(reasoning_content="0123456789abcdef" * 8)
        with self.assertRaises(reasoning.ThinkingStopped):
            decode([repeat] * 3)
        self.assertFalse(seen)
        out = decode([repeat, repeat, _delta(content="Visible"), _finish("length"), b"[DONE]"])
        self.assertEqual(out.text, "Visible")
        with self.assertRaisesRegex(RavenError, "without returning any text"):
            decode([_finish("length"), b"[DONE]"])

    def test_kapitsa_recounts_and_retries_once_in_same_budget(self):
        notice = Mock()
        with (patch.dict(control._KAPITSA, {42: ("m", {"chat_template_kwargs": {"enable_thinking": True}})}),
              patch.object(turn, "prepare_turn", return_value=turn.PreparedTurn(
                  {"max_tokens": 4096, "tool_choice": "none", "messages": []}, 50)),
              patch.object(turn.TurnBudget, "count", return_value=52),
              patch.object(turn, "_stream_completion", side_effect=[
                  reasoning.ThinkingStopped(3712), stream._StreamOutcome("OK", "stop", 52, 2)]) as send):
            reply = turn.stream_chat(42, "m", "hello", context=SessionState(context_size=32768), on_notice=notice)
        first, last = send.call_args_list
        self.assertEqual(first.args[2]["max_tokens"], 3712)
        self.assertEqual(last.args[2]["max_tokens"], 384)
        self.assertFalse(last.args[2]["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(reply.context_usage, (52, 0, 0))
        self.assertEqual(reply.output_reservation, 384)
        self.assertEqual(reply.output_tokens, 3714)
        notice.assert_called_once()

    def test_cancellation_prevents_retry(self):
        cancel = threading.Event()
        with (patch.dict(control._KAPITSA, {42: ("m", {"chat_template_kwargs": {"enable_thinking": True}})}),
              patch.object(turn, "_stream_completion", side_effect=reasoning.ThinkingStopped()) as send):
            with self.assertRaises(KeyboardInterrupt):
                turn.stream_chat(42, "m", "hello", on_notice=lambda _: cancel.set(), cancel_event=cancel)
        send.assert_called_once()
