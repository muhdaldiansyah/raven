"""Recommendation policy rejects unsupported estimates and preserves ordering."""
from copy import deepcopy
import unittest

from raven.models import advisor, recommendation as policy
from test_advisor import encode, payload


DISK = 20_000_000_000


def snapshot(category="fast", changes=None):
    doc = payload()
    if changes:
        doc["models"][0].update(changes)
    return advisor.normalize(encode(doc), policy.PROFILE[category])


def select(doc, category="fast", **kwargs):
    return policy.select(doc, category, runtime_mode=kwargs.pop("runtime_mode", "cpu"),
                         disk_free_bytes=kwargs.pop("disk_free_bytes", DISK), **kwargs)


class RecommendationTests(unittest.TestCase):
    def test_default_and_custom_are_not_modified(self):
        result = select(snapshot())
        self.assertEqual(len(result.recommendations), 1)
        self.assertEqual(result.hardware_status, "snapshot_only")
        self.assertTrue(result.visible[0].verification_required)
        self.assertEqual(result.visible[0].status, "estimated")

    def test_fail_closed_candidate_matrix(self):
        cases = [
            ({"can_run": False}, "provider_not_runnable"),
            ({"engine": "ollama"}, "unsupported_engine"),
            ({"uses_multi_gpu": True}, "unsupported_runtime_requirements"),
            ({"pack": {"name": "pack"}}, "unsupported_runtime_requirements"),
            ({"recipe": {"lookup_file": "lookup.bin", "notes": []}}, "unsupported_runtime_requirements"),
            ({"artifact_filename": "model-00001-of-00002.gguf"}, "split_gguf"),
            ({"artifact_filename": "model-1-of-2.gguf"}, "split_gguf"),
            ({"artifact_repo_id": None}, "missing_gguf_artifact"),
            ({"artifact_filename": "CON.gguf"}, "unsafe_local_filename"),
            ({"fit_type": "partial_offload", "placement": {"kind": "expert_offload"}}, "unsupported_placement"),
            ({"placement": None}, "unsupported_placement"),
            ({"context_length": 4096}, "insufficient_or_unknown_context"),
            ({"max_context_tokens": None}, "insufficient_or_unknown_context"),
            ({"vram_required_bytes": 12_000_000_000}, "insufficient_or_unknown_memory"),
            ({"vram_required_bytes": 0}, "insufficient_or_unknown_memory"),
        ]
        for changes, reason in cases:
            with self.subTest(changes=changes):
                result = select(snapshot(changes=changes))
                self.assertFalse(result.recommendations)
                self.assertEqual(result.rejected[0][1], reason)

    def test_disk_and_unknown_memory(self):
        doc = snapshot()
        self.assertEqual(select(doc, disk_free_bytes=3_000_000_000).rejected[0][1],
                         "insufficient_or_unknown_disk")
        self.assertFalse(select(doc, disk_free_bytes=None).recommendations)
        doc["hardware"]["ram_available_bytes"] = None
        self.assertFalse(select(doc).recommendations)

    def test_hardware_identity_and_reduced_budget(self):
        doc = snapshot()
        current = deepcopy(doc["hardware"])
        result = select(doc, current_hardware=current)
        self.assertEqual(result.hardware_status, "identity_matched")
        current["cpu"] = "different"
        self.assertEqual(select(doc, current_hardware=current).hardware_status, "hardware_changed")
        current = deepcopy(doc["hardware"])
        current["ram_available_bytes"] = 2_000_000_000
        self.assertFalse(select(doc, current_hardware=current).recommendations)
        self.assertEqual(doc["hardware"]["ram_available_bytes"], 10_000_000_000)

    def test_apple_unified_memory_not_double_counted(self):
        doc = snapshot(changes={"fit_type": "full_gpu", "placement": {"kind": "gpu"}})
        doc["hardware"].update(os="darwin", gpus=[{"name": "M2", "vendor": "apple",
            "vram_bytes": 16_000_000_000, "usable_vram_bytes": 6_000_000_000, "shared_memory": True}])
        self.assertTrue(select(doc, runtime_mode="metal").recommendations)
        self.assertFalse(select(doc, runtime_mode="cpu").recommendations)
        doc["models"][0]["vram_required_bytes"] = 7_000_000_000
        self.assertFalse(select(doc, runtime_mode="metal").recommendations)

    def test_quality_evidence_is_required_only_for_quality(self):
        changes = {"benchmark_status": "none", "benchmark_source": "none"}
        self.assertTrue(select(snapshot(changes=changes)).recommendations)
        result = select(snapshot("best_quality", changes), "best_quality")
        self.assertEqual(result.rejected[0][1], "insufficient_quality_evidence")
        for change in ({"benchmark_confidence": 0}, {"benchmark_basis": "math"},
                       {"benchmark_status": "self_reported", "benchmark_source": "self_reported"}):
            self.assertFalse(select(snapshot("best_quality", change), "best_quality").recommendations)

    def test_ranking_and_caps(self):
        raw = payload()
        prototype = raw["models"][0]
        raw["models"] = []
        for i in range(15):
            raw["models"].append(dict(prototype, model_id=f"test/model{i}",
                artifact_filename=f"model{i}.gguf", estimated_tok_per_sec=30+i,
                quality_score=60-i))
        raw["models"].append(dict(raw["models"][-1], estimated_tok_per_sec=30))
        fast = select(advisor.normalize(encode(raw), "fast"))
        quality = select(advisor.normalize(encode(raw), "usable"), "best_quality")
        self.assertEqual(len(fast.recommendations), 10)
        self.assertEqual(len(fast.visible), 3)
        self.assertEqual(fast.visible[0].candidate["model_id"], "test/model14")
        self.assertEqual(quality.visible[0].candidate["model_id"], "test/model0")
        self.assertIn(("test/model14", "duplicate_candidate"), fast.rejected)

    def test_empty_and_profile_mismatch(self):
        doc = snapshot()
        doc["models"] = []
        self.assertEqual(select(doc).visible, ())
        with self.assertRaises(advisor.AdvisorError):
            select(doc, "best_quality")
