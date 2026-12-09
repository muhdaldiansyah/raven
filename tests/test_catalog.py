"""Offline model category browsing and rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.models import advisor, advisor_cache, registry
from raven.tui import catalog, selector
from raven.glyphs import _ASCII_GLYPHS
from test_advisor import payload, encode


class CatalogTests(unittest.TestCase):
    def test_default_advanced_and_custom_categories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            models = root / "models"
            models.mkdir()
            other = models / "other.gguf"
            other.touch()
            self.assertEqual(catalog.CATEGORIES, ("Default", "Advanced", "Custom"))
            self.assertEqual(catalog.RECOMMENDATIONS, ())
            self.assertEqual(catalog.local_choices("Default", root), ())
            self.assertIn("install.py", catalog.unavailable("Default", root))
            self.assertEqual(catalog.local_choices("Advanced", root), ())
            self.assertIn("never downloaded", catalog.unavailable("Advanced", root))
            default = models / registry.DEFAULT_MODEL
            default.touch()
            self.assertEqual(catalog.local_choices("Default", root), (default,))
            first = models / registry.ADVANCED_MODEL
            first.touch()
            # One shard of two: Advanced is incomplete and never selectable.
            self.assertEqual(catalog.local_choices("Advanced", root), ())
            self.assertIn("1 of 2 shards", catalog.unavailable("Advanced", root))
            self.assertEqual(len(catalog.incomplete(root)), 1)
            self.assertEqual(catalog.local_choices("Custom", root), (default, other))
            second = models / registry.ADVANCED_MODEL.replace("00001-of", "00002-of")
            second.touch()
            self.assertEqual(catalog.local_choices("Advanced", root), (first,))
            self.assertEqual(catalog.local_choices("Custom", root), (default, first, other))
            self.assertEqual(catalog.incomplete(root), ())

    def test_offline_cache_and_show_more(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            doc = payload()
            prototype = doc["models"][0]
            doc["models"] = [dict(prototype, model_id=f"test/model{i}",
                artifact_filename=f"model{i}.gguf", estimated_tok_per_sec=30+i) for i in range(6)]
            advisor_cache.save(advisor.normalize(encode(doc), "fast"), root)
            with patch.object(catalog.sys, "platform", "linux"), patch.object(
                catalog.shutil, "disk_usage", return_value=type("Disk", (), {"free": 20_000_000_000})()):
                b = catalog.browse("Fast", root)
            self.assertEqual(len(b.rows), 6)
            self.assertEqual(len(b.visible), 3)
            self.assertEqual(b.enter(), catalog.PENDING)
            b.move(-1)
            self.assertEqual(b.index, 3)
            self.assertIsNone(b.enter())
            self.assertEqual(len(b.visible), 6)
            self.assertEqual(b.enter(), catalog.PENDING)
            text = "".join(t for _, t in selector.recommendation_fragments(100,24,_ASCII_GLYPHS,b))
            self.assertIn("cached estimates", text)
            self.assertIn("tok/s", text)

    def test_browse_refreshes_live_hardware_on_every_open(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            doc = payload()
            prototype = doc["models"][0]
            doc["models"] = [dict(prototype, model_id=f"test/model{i}",
                artifact_filename=f"model{i}.gguf", estimated_tok_per_sec=30+i) for i in range(6)]
            advisor_cache.save(advisor.normalize(encode(doc), "fast"), root)
            snap = advisor_cache.load("fast", root)
            live = dict(snap["hardware"], ram_available_bytes=1, ram_budget_bytes=1)
            with patch.object(catalog.sys, "platform", "linux"), patch.object(
                catalog.shutil, "disk_usage", return_value=type("Disk", (), {"free": 20_000_000_000})()):
                with patch.object(catalog.advisor_provider, "observe_hardware", return_value=live):
                    self.assertFalse(catalog.browse("Fast", root).rows)
                # Provider unavailable: snapshot budget still lists candidates.
                with patch.object(catalog.advisor_provider, "observe_hardware",
                                   side_effect=advisor.AdvisorError("offline")):
                    self.assertEqual(len(catalog.browse("Fast", root).rows), 6)

    def test_missing_cache_and_category_render(self):
        with TemporaryDirectory() as tmp:
            b = catalog.browse("Best Quality", Path(tmp))
            self.assertFalse(b.rows)
            self.assertEqual(b.enter(), catalog.EMPTY)
            b.move(1)
            self.assertEqual(b.index, 0)
        text = "".join(t for _, t in selector.category_fragments(80, _ASCII_GLYPHS, 0))
        for category in catalog.CATEGORIES:
            self.assertIn(category, text)
