"""Offline model category browsing and rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from raven.models import registry
from raven.tui import catalog, selector
from raven.glyphs import _ASCII_GLYPHS


class CatalogTests(unittest.TestCase):
    def test_default_advanced_and_custom_categories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            models = root / "models"
            models.mkdir()
            other = models / "other.gguf"
            other.touch()
            self.assertEqual(catalog.CATEGORIES, ("Default", "Advanced", "Custom"))
            self.assertEqual(catalog.local_choices("Default", root), ())
            self.assertIn("raven.setup.installer", catalog.unavailable("Default", root))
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

    def test_category_render(self):
        text = "".join(t for _, t in selector.category_fragments(80, _ASCII_GLYPHS, 0))
        for category in catalog.CATEGORIES:
            self.assertIn(category, text)
