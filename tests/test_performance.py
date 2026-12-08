"""Performance measurements are bounded and independent of conversation data."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.chat.turn import Reply
from raven.models import performance as perf
from raven.models.registry import ModelSettings


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "models").mkdir()
        self.path = self.root / "models" / "test.gguf"
        self.path.write_bytes(b"weights")
        self.settings = ModelSettings(self.path.name)
        self.reply = Reply("private answer", "stop", 90, 64, 20.0)
        self.now = 10000000

    def test_minimum_samples_median_and_no_content(self):
        for i, rate in enumerate((20, 30, 10)):
            self.assertTrue(perf.record(self.settings, replace(self.reply, decode_tps=rate),
                                        self.root, now=self.now+i))
            if i < 2:
                self.assertIsNone(perf.observed(self.settings, self.root, now=self.now+i))
        result = perf.observed(self.settings, self.root, now=self.now+2)
        self.assertEqual(result, perf.Observed(3, 20, 10, 30))
        self.assertNotIn("private answer", (self.root / perf.STORE).read_text())

    def test_excluded_samples(self):
        for change in ({"finish": "length"}, {"searched": True}, {"inference_calls": 2},
                       {"output_tokens": 31}, {"output_tokens": None}, {"decode_tps": None},
                       {"decode_tps": float("nan")}, {"decode_tps": -1}, {"decode_tps": True}):
            self.assertFalse(perf.record(self.settings, replace(self.reply, **change), self.root, now=self.now))
        self.assertFalse((self.root / perf.STORE).exists())

    def test_identity_reasoning_mutation_and_expiry(self):
        for i in range(3):
            perf.record(self.settings, self.reply, self.root, now=self.now+i)
        self.assertIsNone(perf.observed(ModelSettings(self.path.name, "on"), self.root, now=self.now+3))
        self.assertIsNone(perf.observed(self.settings, self.root, now=self.now+perf.TTL+3))
        self.path.write_bytes(b"changed weights")
        self.assertIsNone(perf.observed(self.settings, self.root, now=self.now+3))

    def test_caps_and_atomic_failure(self):
        for i in range(25):
            perf.record(self.settings, replace(self.reply, decode_tps=i+1), self.root, now=self.now+i)
        stats = perf.observed(self.settings, self.root, now=self.now+25)
        self.assertEqual(stats.samples, 20)
        self.assertEqual(stats.min_tps, 6)
        before = (self.root / perf.STORE).read_bytes()
        with patch.object(perf.os, "replace", side_effect=OSError("disk full")):
            self.assertFalse(perf.record(self.settings, self.reply, self.root, now=self.now+26))
        self.assertEqual((self.root / perf.STORE).read_bytes(), before)

    def test_corrupt_store_and_missing_model_fail_safe(self):
        target = self.root / perf.STORE
        target.parent.mkdir()
        target.write_text("invalid JSON")
        self.assertIsNone(perf.observed(self.settings, self.root, now=self.now))
        self.assertTrue(perf.record(self.settings, self.reply, self.root, now=self.now))
        self.path.unlink()
        self.assertFalse(perf.record(self.settings, self.reply, self.root, now=self.now))
        self.assertIsNone(perf.observed(self.settings, self.root, now=self.now))


    def test_unknown_identity_fields_are_not_retained(self):
        target = self.root / perf.STORE
        target.parent.mkdir()
        identity = perf._identity(self.settings, self.root)
        identity["unexpected"] = "private content"
        target.write_text(json.dumps({"schema": perf.SCHEMA, "rows": [
            {"identity": identity, "samples": [{"at": self.now, "tps": 20, "tokens": 64}]}
        ]}))
        self.assertTrue(perf.record(self.settings, self.reply, self.root, now=self.now))
        self.assertNotIn("private content", target.read_text())
