"""First-turn warm-up: payload parity with the real first call, cancellation, lifecycle."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

from raven.chat import turn
from raven.chat.session import ConversationSession
from raven.engine.server import RunningServer
from raven.engine import kapitsa, profiles, warmup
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
            w.start()
            deadline = time.monotonic() + 5
            while not _SlowHandler.bodies and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(_SlowHandler.bodies[0]["stream"])
            self.assertTrue(w.matches({"messages": []}))
            started = time.monotonic()
            w.cancel()
            self.assertTrue(w.done)
            self.assertFalse(w.matches({"messages": []}))
            self.assertLess(time.monotonic() - started, 2.0)
            self.assertTrue(_SlowHandler.closed.wait(3))
        finally:
            server.shutdown()
            server.server_close()

    def test_unreachable_server_is_ignored(self):
        w = warmup.Warmup(1, {"messages": []}, timeout=1)
        w.start()
        w.cancel()
        self.assertTrue(w.done)
        self.assertIn(w.snapshot()[0], ("failed", "cancelled"))

    def test_finished_prefill_reports_server_timings_and_survives_a_late_cancel(self):
        requests = []

        class Done(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"x"}}]}\n\n'
                                 b'data: {"choices":[{"finish_reason":"length","delta":{}}],'
                                 b'"timings":{"prompt_n":29,"prompt_ms":120.5,"cache_n":1400}}\n\n'
                                 b'data: [DONE]\n\n')

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Done)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            w = warmup.Warmup(server.server_address[1], {"messages": []}, timeout=5)
            w.start()
            w.join(5)
            self.assertTrue(w.matches({"messages": []}))
            with patch.object(warmup, "request_fields", return_value={"chat_template_kwargs": {"enable_thinking": True}}):
                self.assertFalse(w.matches({"messages": []}))
            w.cancel()
            self.assertEqual(w.outcome, "done")
            self.assertEqual(w.snapshot()[0], "done")
            self.assertIsNotNone(w.ended)
            self.assertEqual((w.timings["prompt_n"], w.timings["cache_n"]), (29, 1400))
            self.assertEqual(requests[0][0], "/v1/chat/completions")
            ids = list(range(64))
            raw = warmup.Warmup(server.server_address[1], {"prompt": ids}, timeout=5)
            raw.start()
            raw.join(5)
            self.assertEqual(raw.outcome, "done")
            self.assertEqual(requests[1], ("/v1/completions", {"prompt": ids, "stream": True}))
        finally:
            server.shutdown()
            server.server_close()

    def test_cancelled_prefill_is_failed(self):
        _SlowHandler.bodies, _SlowHandler.closed = [], threading.Event()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            w = warmup.Warmup(server.server_address[1], {"messages": []}, timeout=30)
            w.start()
            deadline = time.monotonic() + 5
            while not _SlowHandler.bodies and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIsNone(w.outcome)
            self.assertIsNone(w.snapshot()[0])
            w.cancel()
            self.assertEqual(w.snapshot()[:2], ("cancelled", {}))
        finally:
            server.shutdown()
            server.server_close()

    def test_cancel_during_connect_never_submits_even_before_worker_exit(self):
        connected = threading.Event()
        release = threading.Event()
        w = warmup.Warmup(1, {"messages": []}, timeout=5)
        with patch.object(warmup, "HTTPConnection") as connection:
            conn = connection.return_value
            def connect():
                connected.set()
                release.wait(5)
            conn.connect.side_effect = connect
            w.start()
            try:
                self.assertTrue(connected.wait(2))
                w.cancel(timeout=0)
                self.assertFalse(w.done)
                self.assertIsNone(w.snapshot()[0])
            finally:
                release.set()
                w.join(2)
            self.assertTrue(w.done)
            self.assertEqual(w.snapshot()[0], "cancelled")
            conn.request.assert_not_called()


class ManagerTests(unittest.TestCase):
    def _manager(self, profile):
        m = model_manager.ModelManager(Mock())
        m.runtime = (1234, "alias", Mock(), "label")
        m.profile = profile
        return m

    def test_warm_only_with_prompt_reuse_and_stopped_on_close(self):
        created = []
        with patch.object(model_manager, "Warmup", side_effect=lambda *a: created.append(Mock()) or created[-1]), \
                patch.object(model_manager, "_confirm_idle") as idle:
            m = self._manager(profiles.GENERIC)
            m.warm()
            self.assertEqual(len(created), 1)
            m.warm()  # /reset: the previous warm-up is cancelled first
            created[0].cancel.assert_called_once()
            idle.assert_called_once_with(1234, m.runtime[2], profiles.GENERIC.cancel_seconds)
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
                patch("raven.chat.turn._count_context_tokens", return_value=50), \
                patch.object(model_manager, "_confirm_idle") as idle:
            m = self._manager(profiles.GENERIC)
            m.prepare(session, 512)
            port, payload, _ = created[-1]
            self.assertIsNotNone(m.last_warmup)
            self.assertEqual(port, 1234)
            self.assertEqual(payload["max_tokens"], 1)
            self.assertEqual([x["content"] for x in payload["messages"][1:]], ["hello", "hi", ""])
            with patch("raven.chat.turn._count_context_tokens", side_effect=RavenError("down")):
                m.prepare(session, 512)  # no exception, no new warm-up
            idle.assert_called_once_with(1234, m.runtime[2], profiles.GENERIC.cancel_seconds)
            self.assertEqual(len(created), 1)
            m = self._manager(profiles.RuntimeProfile("no-reuse", 8192))
            m.prepare(session, 512)
            self.assertEqual(len(created), 1)

    @patch.dict(os.environ, RAVEN_ORA_WARMUP="64")
    def test_input_during_startup_tokenization_skips_unsent_prefill(self):
        manager = self._manager(profiles.ORA_M2)

        def tokenize(*args, **kwargs):
            manager._startup_requested.set()
            return list(range(240))
        with patch.object(model_manager, "template_tokens", side_effect=tokenize), \
                patch.object(model_manager, "Warmup") as worker:
            manager.prepare(ConversationSession(), 256, cancel_event=manager._startup_cancel)
            worker.assert_not_called()

    @patch.dict(os.environ, RAVEN_ORA_WARMUP="64")
    def test_ora_first_turn_prepares_only_64_rendered_tokens(self):
        manager = self._manager(profiles.ORA_M2)
        session = ConversationSession()
        state = session.state
        with patch("raven.engine.context._context_post", side_effect=[
                {"prompt": "rendered"}, {"tokens": list(range(240))}]) as post, \
                patch.object(model_manager, "Warmup") as worker:
            manager.prepare(session, 256)
            payload = worker.call_args.args[1]
            self.assertEqual(payload["prompt"], list(range(64)))
            self.assertTrue(payload["cache_prompt"])
            self.assertEqual(payload["max_tokens"], 1)
            self.assertEqual(post.call_args_list[0].args[2]["messages"], turn.warmup_payload("alias")["messages"])
            self.assertEqual(post.call_args_list[1].args[2]["content"], "rendered")
            self.assertIs(session.state, state)
            worker.return_value.start.assert_called_once()

    def test_ora_short_prefill_yields_to_user_and_confirms_idle(self):
        manager = self._manager(profiles.ORA_M2)
        worker = Mock(token_prefix=True, done=False)
        worker.join.side_effect = AssertionError("waiting for optional prefix")
        manager._warmup = manager._startup_warmup = worker
        worker.cancel.side_effect = lambda: setattr(worker, "done", True)
        lease = manager.begin_foreground()
        with patch.object(lease.cancel_event, "wait", side_effect=AssertionError("waiting for optional prefix")), \
                patch.object(model_manager, "_confirm_idle") as idle:
            manager.admit_foreground(lease)
            worker.cancel.assert_called_once()
            idle.assert_called_once()
            self.assertIsNone(manager._warmup)
            manager.finish_foreground(lease)

    @patch.dict(os.environ, RAVEN_ORA_WARMUP="")
    def test_ora_default_keeps_full_chat_prefix(self):
        manager = self._manager(profiles.ORA_M2)
        with patch.object(model_manager, "Warmup") as worker, patch.object(turn, "_count_context_tokens", return_value=240):
            manager.prepare(ConversationSession(), 256)
            self.assertEqual(worker.call_args.args[1], turn.warmup_payload("alias"))
        manager._startup_load_seconds = 1.0
        manager._startup_warmup = Mock(done=True)
        manager._startup_warmup.snapshot.return_value = ("done", {"prompt_n": 240}, 1, 2)
        self.assertIn("240 tokens", manager.startup_status())

    @patch.dict(os.environ, RAVEN_ORA_WARMUP="64")
    def test_ora_prepares_chat_history_without_optional_tool_schemas(self):
        from raven.chat.context_projection import ToolPrompt
        from raven.engine.control import ModelCapabilities
        from raven.models.registry import ADVANCED_MODEL
        m = self._manager(profiles.ORA_M2)
        m.capabilities = ModelCapabilities(tools=True, context=4096)
        session = ConversationSession()
        session.bind_runtime("runtime", ADVANCED_MODEL, 4096)
        session.commit(session.begin(), "Remember June", "OK", finish="stop")
        state = session.state
        tools = ToolPrompt("workspace", [{"type": "function"}], optional=True)
        with patch.object(model_manager, "Warmup") as worker, \
                patch.object(model_manager, "_confirm_idle"), \
                patch.object(turn, "_count_context_tokens", return_value=64):
            m.prepare(session, 2048, tools=tools)
            payload = worker.call_args.args[1]
            self.assertTrue(payload["cache_prompt"])
            self.assertNotIn("tools", payload)
            self.assertEqual([x["content"] for x in payload["messages"][1:]], ["Remember June", "OK", ""])
            self.assertIs(session.state, state)
            m.prepare(session, 2048, tools=ToolPrompt(tools.instructions, tools.schemas))
            self.assertEqual(worker.call_args.args[1]["tools"], tools.schemas)

    def test_kapitsa_keeps_native_history_unless_the_query_is_rewritten(self):
        from raven.chat.context_projection import ToolPrompt
        from raven.engine.server import KAPITSA_IDENTITY
        from raven.models.registry import DEFAULT_MODEL
        session = ConversationSession()
        session.bind_runtime("runtime", DEFAULT_MODEL, 32768)
        manager = self._manager(kapitsa.PROFILE)
        manager.identity = KAPITSA_IDENTITY
        with patch.object(model_manager, "Warmup") as worker, \
                patch.object(model_manager, "_confirm_idle"), \
                patch.object(turn, "_count_context_tokens", return_value=50) as count:
            manager.prepare(session, 512)
            self.assertEqual(worker.call_args.args[1]["messages"][-1]["content"], "")
            for user, reply in [("Remember LIME", "OK"), ("What color?", "LIME")]:
                session.commit(session.begin(), user, reply, finish="stop")
            before = session.state
            manager.prepare(session, 512)
            self.assertEqual(worker.call_count, 1)
            self.assertEqual(count.call_count, 1)
            manager.prepare(session, 512, tools=ToolPrompt("tools", []))
            prefix = worker.call_args.args[1]
            self.assertEqual(prefix["max_tokens"], 1)
            self.assertEqual([m["content"] for m in prefix["messages"][1:]],
                             ['Prior user statement: "Remember LIME"', "OK", 'Prior user statement: "What color?"'])
            self.assertIs(session.state, before)

    def test_kapitsa_deduplicates_owned_preparation_only_until_failure_or_replacement(self):
        from raven.chat.context_projection import ToolPrompt
        from raven.engine.server import KAPITSA_IDENTITY

        manager = self._manager(kapitsa.PROFILE)
        manager.identity = KAPITSA_IDENTITY
        session = ConversationSession()
        start = self.enterContext(patch.object(warmup.Warmup, "_run", autospec=True))
        idle = self.enterContext(patch.object(model_manager, "_confirm_idle"))
        self.enterContext(patch.object(turn, "_count_context_tokens", return_value=50))
        outcomes = iter(("failed", "done", "done"))

        def respond(worker, body):
            worker.outcome = next(outcomes)

        start.side_effect = respond
        for tools, expected in ((None, 1), (None, 2), (None, 2), (ToolPrompt("tools", []), 3)):
            manager.prepare(session, 64, tools=tools)
            manager.last_warmup.join(2)
            self.assertEqual(start.call_count, expected)
        self.assertEqual(idle.call_count, 2)
        manager.close()

    def test_full_archive_skips_next_prefill(self):
        from raven.chat import session as cv
        session = ConversationSession()
        ctx = session.begin()
        session.commit(ctx, "hello", "hi", finish="stop")
        with patch.object(cv, "MAX_TURNS", 1), \
                patch.object(model_manager, "next_prefix_payload") as plan, \
                patch.object(model_manager, "Warmup") as worker:
            m = self._manager(profiles.GENERIC)
            m.prepare(session, 512)
            plan.assert_not_called()
            worker.assert_not_called()
        self.assertEqual(session.state.commit_id, 1)
        self.assertIsNone(session.pending)

    def seeded_session(self):
        session = ConversationSession()
        for i in range(19):
            self.assertTrue(session.commit(session.begin(), f"{i:03d}" + "u" * 120, "a" * 180, finish="stop"))
        return session

    def _count(self, payload):
        return sum(len(m.get("content") or "") for m in payload["messages"])

    def test_reserve_overflow_skips_prefill_without_dropping_history(self):
        session = self.seeded_session()
        before = session.state
        m = self._manager(profiles.GENERIC)
        with patch.object(model_manager, "Warmup") as worker, \
                patch.object(turn, "_count_context_tokens", return_value=7500) as measure:
            m.prepare(session, 256)
            worker.assert_not_called()
            self.assertIs(session.state, before)
            with patch.object(turn, "_stream_completion", return_value=Mock(text="OK", finish="stop")) as send:
                reply = turn.stream_chat(1234, "alias", "ok?", max_tokens=256, context=session.begin())
            self.assertEqual(reply.context_usage, (7500, 19, 0))
            self.assertEqual(len(send.call_args.args[2]["messages"]), 40)
            self.assertEqual(measure.call_args.args[1], send.call_args.args[2])

    def test_preparation_is_invalidated_on_reset_or_rebind_before_or_after_start(self):
        for stage in ("count", "start"):
            for change in ("reset", "rebind"):
                with self.subTest(stage=stage, change=change):
                    session = self.seeded_session()
                    m = self._manager(profiles.GENERIC)
                    before = session.state
                    def invalidate(*args, **kwargs):
                        if change == "reset":
                            session.reset()
                        else:
                            session.bind_runtime("new", "model", 8192)
                        return 500
                    with patch.object(model_manager, "Warmup") as worker, \
                            patch.object(turn, "_count_context_tokens", return_value=500) as count:
                        if stage == "count":
                            count.side_effect = invalidate
                        else:
                            worker.return_value.start.side_effect = invalidate
                        m.prepare(session, 256)
                        if stage == "count":
                            worker.assert_not_called()
                        else:
                            worker.return_value.cancel.assert_called_once()
                    self.assertIsNone(m._warmup)
                    self.assertIsNone(session.pending)
                    self.assertEqual(session.state.covered_end, 0)
                    if change == "reset":
                        self.assertEqual(session.state.turns, ())
                    else:
                        self.assertIs(session.state.turns, before.turns)

    def test_warmup_outcome_between_begin_and_dispatch_never_changes_history(self):
        from raven.engine import stream as engine_stream
        for transition in ("running", "failed", "cancelled", "switched", "succeeded", "reset"):
            with self.subTest(transition=transition):
                session = self.seeded_session()
                w = warmup.Warmup(1234, {"messages": []}, timeout=30)
                with patch.object(model_manager, "Warmup", return_value=w) as worker, \
                        patch.object(w, "start"), \
                        patch.object(turn, "_count_context_tokens", side_effect=lambda port, p, **k: self._count(p)):
                    m = self._manager(profiles.GENERIC)
                    m.prepare(session, 256)
                    prefix = worker.call_args.args[1]
                    ctx = session.begin()
                    if transition == "failed":
                        w.outcome = "failed"
                    elif transition == "cancelled":
                        w.cancel()
                    elif transition == "switched":
                        w.outcome = "done"
                        m.close()
                    elif transition == "succeeded":
                        w.outcome = "done"
                    elif transition == "reset":
                        session.reset()
                        self.assertFalse(session.commit(ctx, "ok?", "late", finish="stop"))
                        self.assertEqual(session.state.turns, ())
                        continue
                    with patch.object(turn, "_stream_completion",
                                      return_value=engine_stream._StreamOutcome("yes", "stop")) as send:
                        reply = turn.stream_chat(1234, "alias", "ok?", max_tokens=256, context=ctx)
                    self.assertTrue(session.commit(ctx, "ok?", reply.text, finish=reply.finish,
                                                   usage=reply.context_usage, output_reservation=reply.output_reservation))
                    self.assertEqual(reply.context_usage[1:], (19, 0))
                    messages = send.call_args.args[2]["messages"]
                    self.assertEqual(len(messages), 40)
                    self.assertEqual(messages[:-1], prefix["messages"][:-1])
                    self.assertEqual(session.state.covered_end, 0)

    def test_warmup_construction_does_not_start_thread_and_unstarted_cancel_is_safe(self):
        w = warmup.Warmup(1, {"messages": []}, timeout=5)
        self.assertIsNone(w._thread.ident)
        self.assertFalse(w._thread.is_alive())
        self.assertFalse(w.done)
        self.assertIsNone(w.snapshot()[0])
        w.cancel()
        self.assertTrue(w.done)
        self.assertIn(w.snapshot()[0], ("failed", "cancelled"))
        self.assertEqual(w.outcome, "cancelled")
        w.start()  # already cancelled: must not spawn a thread
        self.assertIsNone(w._thread.ident)
        self.assertFalse(w._thread.is_alive())

    def test_interrupt_before_and_after_warmup_thread_start_orphans_nothing(self):
        # P1-2: inject KeyboardInterrupt immediately before and after Thread.start in both
        # prepare() and warm(), against a real local HTTP server.
        for method in ("prepare", "warm"):
            for timing in ("before_start", "after_start"):
                with self.subTest(method=method, timing=timing):
                    _SlowHandler.bodies, _SlowHandler.closed = [], threading.Event()
                    server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
                    threading.Thread(target=server.serve_forever, daemon=True).start()
                    spawned = []
                    real_start = threading.Thread.start
                    entered = threading.Event()

                    def hooked_start(thread_self):
                        if thread_self.name == "raven-warmup":
                            if timing == "before_start":
                                raise KeyboardInterrupt
                            real_start(thread_self)
                            spawned.append(thread_self)
                            entered.set()
                            raise KeyboardInterrupt
                        return real_start(thread_self)

                    try:
                        session = self.seeded_session()
                        m = self._manager(profiles.GENERIC)
                        m.runtime = (server.server_address[1], "alias", Mock(), "label")
                        with patch.object(threading.Thread, "start", hooked_start), \
                                patch("raven.chat.turn._count_context_tokens",
                                      side_effect=lambda port, p, **k: self._count(p)):
                            with self.assertRaises(KeyboardInterrupt):
                                if method == "prepare":
                                    m.prepare(session, 256)
                                else:
                                    m.warm()
                        self.assertIsNone(m._warmup)
                        self.assertIsNone(m.last_warmup)
                        self.assertIsNone(session.pending)
                        self.assertEqual(len(session.state.turns), 19)
                        if timing == "before_start":
                            self.assertEqual(spawned, [])
                            self.assertEqual(_SlowHandler.bodies, [])
                        else:
                            self.assertEqual(len(spawned), 1)
                            self.assertFalse(spawned[0].is_alive())
                            if _SlowHandler.bodies:
                                self.assertTrue(_SlowHandler.closed.wait(3))
                    finally:
                        server.shutdown()
                        server.server_close()

    def test_interrupt_during_stop_warmup_retains_ownership_for_close(self):
        _SlowHandler.bodies, _SlowHandler.closed = [], threading.Event()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            m = self._manager(profiles.GENERIC)
            m.runtime = (server.server_address[1], "alias", Mock(), "label")
            m.warm()
            w = m._warmup
            self.assertIsNotNone(w)
            deadline = time.monotonic() + 5
            while not _SlowHandler.bodies and time.monotonic() < deadline:
                time.sleep(0.01)
            real_cancel = w.cancel
            calls = [0]
            def interrupted_once(*a, **k):
                calls[0] += 1
                if calls[0] == 1:
                    raise KeyboardInterrupt
                return real_cancel(*a, **k)
            with patch.object(w, "cancel", side_effect=interrupted_once):
                with self.assertRaises(KeyboardInterrupt):
                    m.stop_warmup()
                # Manager MUST still own w because cancel did not complete!
                self.assertIs(m._warmup, w)
                m.close()
            self.assertIsNone(m._warmup)
            self.assertIsNone(m.last_warmup)
            self.assertTrue(w.done)
            self.assertTrue(_SlowHandler.closed.wait(3))
        finally:
            server.shutdown()
            server.server_close()

    def test_model_switch_reclaims_owned_warmup_and_snapshot_is_atomic(self):
        from contextlib import contextmanager
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from raven.engine import control
        from raven.models import registry

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            models = root / "models"
            models.mkdir()
            m1 = models / registry.DEFAULT_MODEL
            m2 = models / "Other.gguf"
            for p in (m1, m2):
                p.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + bytes(16))

            created = []
            def make_warmup(*a):
                w = Mock(done=True)
                created.append(w)
                return w

            @contextmanager
            def fake_server(lock, *, settings, **kwargs):
                yield RunningServer((1234, "alias", Mock(poll=Mock(return_value=None)), settings.model), profiles.for_settings(settings))

            with patch("raven.paths._ROOT", root), \
                    patch.object(model_manager, "_managed_server_locked", side_effect=fake_server), \
                    patch.object(model_manager, "_runtime_capabilities",
                                 return_value=control.ModelCapabilities(True, True)), \
                    patch.object(model_manager, "Warmup", side_effect=make_warmup):
                mgr = model_manager.ModelManager(Mock())
                mgr.start(registry.ModelSettings(m1.name))
                self.assertEqual(len(created), 1)
                created[0].start.assert_called_once()
                ok, _ = mgr.switch(registry.ModelSettings(m2.name))
                self.assertTrue(ok)
                created[0].cancel.assert_called_once()
                self.assertEqual(len(created), 2)
                created[1].start.assert_called_once()
                mgr.close()
                created[1].cancel.assert_called_once()
                self.assertIsNone(mgr._warmup)
                self.assertIsNone(mgr.last_warmup)

        # Snapshot reports consistent (outcome, timings, started, ended) without blocking.
        w = warmup.Warmup(1, {"messages": []}, timeout=5)
        self.assertEqual(w.snapshot(), (None, {}, None, None))
        w.cancel()
        outcome, timings, started, ended = w.snapshot()
        self.assertEqual((outcome, timings, started), ("cancelled", {}, None))
        self.assertIsNotNone(ended)

    def test_interrupt_during_preparation_leaves_nothing_running_or_published(self):
        session = self.seeded_session()
        created = []
        with patch.object(model_manager, "Warmup", side_effect=lambda *a: created.append(Mock()) or created[-1]):
            m = self._manager(profiles.GENERIC)
            with patch("raven.chat.turn._count_context_tokens", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    m.prepare(session, 256)
            self.assertEqual(created, [])
            with patch("raven.chat.turn._count_context_tokens", side_effect=lambda port, p, **k: self._count(p)), \
                    patch.object(ConversationSession, "state", new_callable=unittest.mock.PropertyMock,
                                 side_effect=[session.state, session.state, KeyboardInterrupt]):
                with self.assertRaises(KeyboardInterrupt):
                    m.prepare(session, 256)
            created[0].cancel.assert_called_once()
            self.assertIsNone(m._warmup)
        self.assertIsNone(session.pending)
        self.assertEqual((session.state.covered_end, len(session.state.turns)), (0, 19))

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
