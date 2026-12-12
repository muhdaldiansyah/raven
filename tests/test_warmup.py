"""First-turn warm-up: payload parity with the real first call, cancellation, lifecycle."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

from raven.chat import turn
from raven.chat.session import ConversationSession
from raven.engine import profiles, warmup
from raven.models import manager as model_manager


def first_call() -> dict:
    sent = []

    def fake_stream(port, alias, payload, **kwargs):
        sent.append(payload)
        return Mock(finish="stop", text="ok", tool_calls=(), input_tokens=1, output_tokens=1,
                    decode_tps=None, predicted_ms=None)
    with patch.object(turn, "_stream_completion", side_effect=fake_stream), \
            patch.object(turn, "_count_context_tokens", return_value=10):
        turn.stream_chat(1, "a", "hi", context=ConversationSession().begin())
    return sent[0]


class PayloadTests(unittest.TestCase):
    def test_warmup_renders_the_first_call_prefix(self):
        real = first_call()
        warm = turn.warmup_payload("a")
        self.assertEqual(warm["messages"][0], real["messages"][0])
        self.assertEqual(warm["messages"][1], {"role": "user", "content": ""})
        for payload in (warm, real):
            self.assertNotIn("tools", payload)
            self.assertNotIn("parallel_tool_calls", payload)
            self.assertEqual(payload["tool_choice"], "none")
        self.assertEqual((warm["max_tokens"], warm["cache_prompt"]), (1, True))


class _SlowHandler(BaseHTTPRequestHandler):
    bodies: list = []
    closed = threading.Event()

    def do_POST(self):
        type(self).bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for _ in range(100):  # a long prefill: write nothing useful until the client goes away
                self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                time.sleep(0.05)
        except OSError:
            type(self).closed.set()

    def log_message(self, *args):
        pass


class WarmupTests(unittest.TestCase):
    def test_streams_and_cancel_disconnects(self):
        _SlowHandler.bodies, _SlowHandler.closed = [], threading.Event()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            w = warmup.Warmup(server.server_address[1], {"messages": []}, timeout=30)
            deadline = time.monotonic() + 5
            while not _SlowHandler.bodies and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(_SlowHandler.bodies[0]["stream"])
            started = time.monotonic()
            w.cancel()
            self.assertTrue(w.done)
            self.assertLess(time.monotonic() - started, 2.0)
            self.assertTrue(_SlowHandler.closed.wait(3))
        finally:
            server.shutdown()
            server.server_close()

    def test_unreachable_server_is_ignored(self):
        w = warmup.Warmup(1, {"messages": []}, timeout=1)
        w.cancel()
        self.assertTrue(w.done)


class ManagerTests(unittest.TestCase):
    def _manager(self, profile):
        m = model_manager.ModelManager(Mock())
        m.runtime = (1234, "alias", Mock(), "label")
        m.profile = profile
        return m

    def test_warm_only_with_prompt_reuse_and_stopped_on_close(self):
        created = []
        with patch.object(model_manager, "Warmup", side_effect=lambda *a: created.append(Mock()) or created[-1]):
            m = self._manager(profiles.GENERIC)
            m.warm()
            self.assertEqual(len(created), 1)
            m.warm()  # /reset: the previous warm-up is cancelled first
            created[0].cancel.assert_called_once()
            m.close()
            created[1].cancel.assert_called_once()
            m = self._manager(profiles.RuntimeProfile("no-reuse", 8192))
            m.warm()
            self.assertEqual(len(created), 2)

    def test_prepare_prefills_the_next_prefix_and_is_best_effort(self):
        from raven.errors import RavenError
        created = []
        session = ConversationSession()
        context = session.begin()
        session.commit(context, "hello", "hi", finish="stop")
        with patch.object(model_manager, "Warmup", side_effect=lambda *a: created.append(a) or Mock()), \
                patch("raven.chat.turn._count_context_tokens", return_value=50):
            m = self._manager(profiles.GENERIC)
            m.prepare(session, 512)
            port, payload, _ = created[-1]
            self.assertEqual(port, 1234)
            self.assertEqual(payload["max_tokens"], 1)
            self.assertEqual([x["content"] for x in payload["messages"][1:]], ["hello", "hi", ""])
            with patch("raven.chat.turn._count_context_tokens", side_effect=RavenError("down")):
                m.prepare(session, 512)  # no exception, no new warm-up
            self.assertEqual(len(created), 1)
            m = self._manager(profiles.RuntimeProfile("no-reuse", 8192))
            m.prepare(session, 512)
            self.assertEqual(len(created), 1)

    def test_confirm_idle_stops_warmup_and_uses_profile_bound(self):
        w = Mock()
        with patch.object(model_manager, "Warmup", return_value=w), \
                patch.object(model_manager, "_confirm_idle") as confirm:
            m = self._manager(profiles.QWEN4_SSD)
            m.warm()
            m.confirm_idle()
        w.cancel.assert_called_once()
        confirm.assert_called_once_with(1234, m.runtime[2], 60)
        self.assertIsNone(profiles.GENERIC.cancel_seconds)


if __name__ == "__main__":
    unittest.main()
