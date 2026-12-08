"""Offline advisor contract checks using synthetic provider-shaped fixtures."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.models import advisor, advisor_cache, advisor_provider


def payload():
    return {
        "hardware": {"os": "linux", "cpu": "CPU", "ram_bytes": 16_000_000_000,
                     "ram_available_bytes": 10_000_000_000, "ram_budget_bytes": 9_000_000_000,
                     "disk_free_bytes": 20_000_000_000, "gpus": []},
        "data": {"source": "index", "built_at": "2026-12-07T13:32:48Z",
                 "benchmark_sources": [{"name": "Example", "version": "v1", "scores": "general"}]},
        "models": [{
            "model_id": "Qwen/Qwen3.5-4B", "artifact_repo_id": "example/model-GGUF",
            "artifact_filename": "model-Q4_K_M.gguf", "quant_type": "Q4_K_M",
            "file_size_bytes": 3_000_000_000, "vram_required_bytes": 4_000_000_000,
            "vram_available_bytes": 9_000_000_000, "estimated_tok_per_sec": 32.0,
            "speed_confidence": "medium", "speed_range_tok_per_sec": [25, 40],
            "quality_score": 30.0, "benchmark_status": "direct", "benchmark_source": "direct",
            "benchmark_confidence": 0.8, "benchmark_basis": "general", "fit_type": "cpu_only",
            "engine": "llama.cpp", "placement": {"kind": "cpu"}, "context_length": 32768,
            "max_context_tokens": 16384, "can_run": True, "uses_multi_gpu": False,
            "recipe": {"command": "never run this", "notes": [], "lookup_file": None},
            "pack": None, "local_path": "/private/model.gguf", "license": "apache-2.0",
        }],
    }


def encode(doc):
    return json.dumps(doc).encode()


class AdvisorTests(unittest.TestCase):
    def test_normalization_strips_recipes_and_paths(self):
        result = advisor.normalize(encode(payload()), "fast", now=1000)
        row = result["models"][0]
        self.assertEqual(row["estimated_tok_per_sec"], 32)
        self.assertEqual(row["placement_kind"], "cpu")
        self.assertNotIn("recipe", row)
        self.assertNotIn("local_path", row)
        self.assertEqual(result["context_length"], 8192)
        self.assertEqual(advisor.validate_snapshot(result, "fast"), result)

    def test_lookup_split_and_unknown_quality(self):
        doc = payload()
        row = doc["models"][0]
        row.update(artifact_filename="model-00001-of-00002.gguf",
                   benchmark_status="none", benchmark_source="none")
        row["recipe"]["notes"] = ["This file leaves the lookup table out."]
        result = advisor.normalize(encode(doc), "fast")["models"][0]
        self.assertTrue(result["split_gguf"])
        self.assertTrue(result["needs_lookup"])
        self.assertIsNone(result["quality_score"])

    def test_bad_rows_are_counted_not_silently_accepted(self):
        doc = payload()
        row = deepcopy(doc["models"][0])
        row["artifact_filename"] = "../outside.gguf"
        doc["models"].append(row)
        result = advisor.normalize(encode(doc), "fast")
        self.assertEqual(len(result["models"]), 1)
        self.assertEqual(result["rejected_rows"], 1)
        doc["models"] = [row]
        with self.assertRaises(advisor.AdvisorError):
            advisor.normalize(encode(doc), "fast")

    def test_speed_floor_empty_and_index_contract(self):
        doc = payload()
        doc["models"][0]["estimated_tok_per_sec"] = 7.99
        with self.assertRaises(advisor.AdvisorError):
            advisor.normalize(encode(doc), "usable")
        doc["models"] = []
        self.assertEqual(advisor.normalize(encode(doc), "fast")["models"], [])
        doc["data"]["source"] = "live"
        with self.assertRaises(advisor.AdvisorError):
            advisor.normalize(encode(doc), "fast")

    def test_malformed_json_rejected(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'[]', b"\xff",
                    b" " * (advisor.MAX_BYTES + 1)):
            with self.subTest(raw=raw[:30]), self.assertRaises(advisor.AdvisorError):
                advisor.strict_json(raw)

    def test_cache_roundtrip_stale_invalid_and_preserve_on_error(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = advisor.normalize(encode(payload()), "fast", now=1000)
            advisor_cache.save(result, root)
            self.assertEqual(advisor_cache.load("fast", root, now=1001), result)
            self.assertIsNone(advisor_cache.load("usable", root, now=1001))
            self.assertIsNone(advisor_cache.load("fast", root, now=1000 + advisor_cache.CACHE_TTL_SECONDS + 1))
            self.assertIsNone(advisor_cache.load("fast", root, now=0))
            with patch("raven.models.advisor_cache.os.replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    advisor_cache.save(result, root)
            self.assertEqual(advisor_cache.load("fast", root, now=1001), result)
            target = root / ".raven/advisor-fast.json"
            target.write_text('{"schema_version":0}')
            self.assertIsNone(advisor_cache.load("fast", root, now=1001))

    @unittest.skipIf(os.name == "nt", "Symlink creation requires Windows privileges")
    def test_cache_outside_workspace_fails_closed(self):
        with TemporaryDirectory() as tmp, TemporaryDirectory() as outside:
            root = Path(tmp)
            private = root / ".raven"
            private.mkdir()
            (private / "advisor-fast.json").symlink_to(Path(outside) / "foreign.json")
            self.assertIsNone(advisor_cache.load("fast", root))
            self.assertIsNone(advisor_cache.load([], root))

    def test_command_is_fixed_and_cpu_only_on_windows(self):
        with TemporaryDirectory() as tmp, patch("raven.models.advisor_provider.sys.platform", "win32"):
            args = advisor_provider.command("usable", Path(tmp))
            self.assertIn("--cpu-only", args)
            self.assertIn("8192", args)
            self.assertNotIn("--live", args)
            self.assertNotIn("--refresh", args)
        with TemporaryDirectory() as tmp:
            with patch("raven.models.advisor_provider.sys.platform", "darwin"), patch(
                "raven.models.advisor_provider.platform.machine", return_value="arm64"):
                self.assertNotIn("--cpu-only", advisor_provider.command("fast", Path(tmp)))

    def test_capture_actual_subprocess_and_hard_limits(self):
        run = advisor_provider._capture
        self.assertEqual(run([sys.executable, "-c", "print('ok')"], dict(os.environ), 3), b"ok\n")
        with self.assertRaises(advisor.AdvisorError):
            run([sys.executable, "-c", "print('x'*10000)"], dict(os.environ), 3, limit=100)
        with self.assertRaises(advisor.AdvisorError):
            run([sys.executable, "-c", "import time; time.sleep(10)"], dict(os.environ), 0.1)
        with self.assertRaises(advisor.AdvisorError):
            run([sys.executable, "-c", "raise SystemExit(3)"], dict(os.environ), 3)
