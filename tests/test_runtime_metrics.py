"""Decode throughput the footer shows: the runtime's own figure, else measured from token arrival."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from raven.agent import build_agent_session, run_agent_turn
from raven.engine import sse, stream
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.tui.render import _format_footer
from raven.chat.turn import Reply


class _Response:
    """An SSE body as Kapitsa or llama.cpp streams it."""
    status = 200

    def __init__(self, chunks):
        self._body = io.BytesIO(b"".join(b"data: " + (c if isinstance(c, bytes) else json.dumps(
            {"model": "m", **c}).encode()) + b"\n\n" for c in chunks))

    def getheader(self, _name, default=""):
        return "text/event-stream"

    def readline(self, limit=-1):
        return self._body.readline(limit)


def _delta(**delta):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}


def _finish(reason="stop", **fields):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}], **fields}


def _decode(chunks, arrivals, *, tools=False):
    """Decode with the clock reading `arrivals` at each generated chunk, in order."""
    clock = iter(arrivals)
    with patch.object(stream.time, "monotonic", side_effect=lambda: next(clock)):
        return stream._decode_response(_Response(chunks), "m", tools, threading.Event(), lambda _e: None)


class MeasuredDecodeTests(unittest.TestCase):
    def test_kapitsa_rate_is_tokens_after_the_first_over_their_arrival_time(self):
        # Kapitsa: an empty role chunk first, a usage chunk last, no timings. 33 tokens in 9 chunks:
        # the first arrives after prefill (t=2.0), the last at t=2.5, so 32 tokens decoded in 0.5 s.
        chunks = [_delta(role="assistant", content=""), *(_delta(content=f"w{i} ") for i in range(9)),
                  _finish(usage={"prompt_tokens": 900, "completion_tokens": 33,
                                 "kapitsa": {"prefill_ms": 1990.0, "kflash": {"source": "MTP", "cycles": 11}}}),
                  b"[DONE]"]
        outcome = _decode(chunks, [2.0 + 0.0625 * i for i in range(9)])
        self.assertAlmostEqual(outcome.decode_tps, 64.0)
        self.assertAlmostEqual(outcome.predicted_ms, 500.0)
        self.assertEqual((outcome.input_tokens, outcome.output_tokens), (900, 33))

    def test_the_runtime_figure_wins_over_the_measurement(self):
        chunks = [*(_delta(content="x") for _ in range(4)),
                  _finish(usage={"completion_tokens": 40},
                          timings={"predicted_per_second": 23.5, "predicted_ms": 1700.0}), b"[DONE]"]
        outcome = _decode(chunks, [1.0, 1.1, 1.2, 1.3])
        self.assertEqual((outcome.decode_tps, outcome.predicted_ms), (23.5, 1700.0))

    def test_too_little_to_measure_reports_nothing(self):
        for tokens, arrivals, reason in ((2, [1.0, 1.0001], "READY"), (16, [1.0, 1.5], "one burst short"),
                                         (40, [1.0, 1.0], "a single burst"), (None, [1.0, 2.0], "no usage")):
            with self.subTest(reason):
                usage = {} if tokens is None else {"usage": {"completion_tokens": tokens}}
                chunks = [*(_delta(content="x") for _ in arrivals), _finish(**usage), b"[DONE]"]
                self.assertIsNone(_decode(chunks, arrivals).decode_tps)
        self.assertIsNone(sse.measured_decode(17, None, None))
        self.assertEqual(sse.measured_decode(17, 1.0, 1.5), (32.0, 500.0))

    def test_reasoning_and_tool_call_tokens_are_generated_tokens(self):
        call = {"index": 0, "id": "c", "type": "function", "function": {"name": "f", "arguments": "{}"}}
        chunks = [_delta(reasoning_content="think"), _delta(tool_calls=[call]),
                  _finish("tool_calls", usage={"completion_tokens": 21}), b"[DONE]"]
        outcome = _decode(chunks, [3.0, 3.25], tools=True)
        self.assertEqual(outcome.tool_calls[0].name, "f")
        self.assertAlmostEqual(outcome.decode_tps, 80.0)
        for chunk, expected in ((_delta(role="assistant", content=""), False), (_finish(), False),
                                ({"choices": []}, False), (_delta(content="a"), True)):
            self.assertIs(sse.generated(chunk), expected)


class TurnDecodeTests(unittest.TestCase):
    def test_a_tool_turn_reports_decoding_over_every_step_not_tool_or_prefill_time(self):
        with TemporaryDirectory() as root:
            (Path(root) / "a.txt").write_text("a\n")
            agent = build_agent_session(root)
            steps = [_StreamOutcome("", "tool_calls", 1800, 21, 40.0, 500.0,
                                    tool_calls=(ToolCall("c1", "list_files", json.dumps({"path": "."})),)),
                     _StreamOutcome("There is one file, a.txt.", "stop", 1850, 41, 80.0, 500.0)]
            with patch("raven.agent.loop._stream_completion", side_effect=steps):
                reply = run_agent_turn(0, "m", "Which files are here?", agent=agent)
        self.assertEqual(reply.output_tokens, 62)
        self.assertAlmostEqual(reply.decode_tps, 60.0)  # (40 x 0.5 s + 80 x 0.5 s) / 1 s

    def test_tool_turn_labels_first_visible_answer_separately(self):
        reply = Reply("Saved.", "stop", 2295, 1183, 10.0, tool_steps=1)
        footer = _format_footer(178.38, reply, ttft=178.35)
        self.assertIn("178.35s to reply (incl. tools)", footer)
        self.assertNotIn("TTFT", footer)

    def test_footer_keeps_its_compact_form(self):
        reply = Reply("ok", "stop", 880, 242, 70.7)
        self.assertEqual(_format_footer(5.42, reply, ttft=2.01),
                         "5.42s total | 2.01s TTFT | 70.7 tok/s | 880 in | 242 out")
        self.assertEqual(_format_footer(0.5, Reply("ok", "stop", 10, 2, None)), "0.50s total | 10 in | 2 out")


if __name__ == "__main__":
    unittest.main()
