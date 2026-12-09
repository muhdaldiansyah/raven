"""Offline model category browsing and rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from raven.models import registry
from raven.tui import catalog, selector
from raven.glyphs import _ASCII_GLYPHS


class CatalogTests(unittest.TestCase):
    def test_fast_qwen4_and_custom_categories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            models = root / "models"
            models.mkdir()
            other = models / "other.gguf"
            other.touch()
            self.assertEqual(catalog.CATEGORIES, ("Fast", "Qwen4", "Custom"))
            self.assertEqual(catalog.local_choices("Qwen4", root), ())
            self.assertIn("not installed", catalog.unavailable("Qwen4", root))
            fast = models / registry.FAST_MODEL
            fast.touch()
            self.assertEqual(catalog.local_choices("Fast", root), (fast,))
            first = models / registry.DEFAULT_MODEL
            first.touch()
            # One shard of two: Qwen4 is incomplete and never selectable.
            self.assertEqual(catalog.local_choices("Qwen4", root), ())
            self.assertIn("1 of 2 shards", catalog.unavailable("Qwen4", root))
            self.assertEqual(len(catalog.incomplete(root)), 1)
            self.assertEqual(catalog.local_choices("Custom", root), (fast, other))
            second = models / registry.DEFAULT_MODEL.replace("00001-of", "00002-of")
            second.touch()
            self.assertEqual(catalog.local_choices("Qwen4", root), (first,))
            self.assertEqual(catalog.local_choices("Custom", root), (fast, first, other))
            self.assertEqual(catalog.incomplete(root), ())

    def test_category_render(self):
        text = "".join(t for _, t in selector.category_fragments(80, _ASCII_GLYPHS, 0))
        for category in catalog.CATEGORIES:
            self.assertIn(category, text)
        self.assertNotIn("cached estimates", text)

    def test_unknown_category_is_rejected(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                catalog.local_choices("Best Quality", Path(tmp))
