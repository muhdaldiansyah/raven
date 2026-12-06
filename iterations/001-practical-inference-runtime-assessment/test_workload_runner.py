import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from raven.model import Reply

spec = importlib.util.spec_from_file_location("workload_runner", Path(__file__).with_name("workload_runner.py"))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)


class FakeModel:
    def __init__(self, cached=0, finish="stop"):
        self.cached, self.finish, self.calls = cached, finish, 0

    def complete(self, messages, *, max_tokens, remaining, on_text):
        self.calls += 1
        on_text("Hello")
        return Reply("Hello", self.finish, 1, 5, self.cached)


class WorkloadRunnerTests(unittest.TestCase):
    def test_streams_through_raven_and_records_each_turn(self):
        model = FakeModel()
        data = {"max_output_tokens": 192, "prompts": [{"id": "one", "prompt": "hi"}, {"id": "two", "prompt": "bye"}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "output.jsonl"
            w.execute(model, data, p, identity="fixture", check_guard=lambda: None)
            rows = [json.loads(line) for line in p.read_text().splitlines()]
            self.assertEqual([x["id"] for x in rows], ["one", "two"])
            self.assertEqual(rows[0]["streamed_text"], "Hello")
            self.assertEqual(rows[0]["result"]["usage"]["charged_output_tokens"], 1)
            with self.assertRaises(FileExistsError):
                w.execute(model, data, p, identity="fixture", check_guard=lambda: None)

    def test_stops_after_cache_reuse(self):
        data = {"max_output_tokens": 192, "prompts": [{"id": "one", "prompt": "hi"}, {"id": "two", "prompt": "bye"}]}
        for model in (FakeModel(cached=1),):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as d:
                w.execute(model, data, Path(d) / "output.jsonl", identity="fixture", check_guard=lambda: None)
                self.assertEqual(model.calls, 1)

    def test_truncation_is_recorded_and_does_not_stop_following_turns(self):
        model = FakeModel(finish="length")
        data = {"max_output_tokens": 192, "prompts": [{"id": "one", "prompt": "hi"}, {"id": "two", "prompt": "bye"}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "out"
            w.execute(model, data, p, identity="fixture", check_guard=lambda: None)
            self.assertEqual(model.calls, 2)
            self.assertEqual(json.loads(p.read_text().splitlines()[0])["result"]["status"], "truncated")

    def test_native_cache_arm_keeps_reported_cache_hits(self):
        model = FakeModel(cached=1)
        data = {"max_output_tokens": 192, "prompts": [{"id": "one", "prompt": "hi"}, {"id": "two", "prompt": "bye"}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "out"
            w.execute(model, data, p, identity="fixture", check_guard=lambda: None, allow_cached=True)
            self.assertEqual(model.calls, 2)
            self.assertEqual(json.loads(p.read_text().splitlines()[1])["result"]["usage"]["cached_tokens"], 1)

    def test_guard_failure_prevents_a_request(self):
        model = FakeModel()
        def stop():
            raise RuntimeError("guard")
        with tempfile.TemporaryDirectory() as d, self.assertRaises(RuntimeError):
            w.execute(model, {"max_output_tokens": 192, "prompts": [{"id": "x", "prompt": "hi"}]},
                      Path(d) / "output.jsonl", identity="fixture", check_guard=stop)
        self.assertEqual(model.calls, 0)


if __name__ == "__main__":
    unittest.main()
