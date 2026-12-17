"""Offline model category browsing and rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from raven.models import registry
from raven.tui import catalog, selector
from raven.glyphs import _ASCII_GLYPHS


class CatalogTests(unittest.TestCase):
    def test_recommended_and_installed_categories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            models = root / "models"
            models.mkdir()
            other = models / "other.gguf"
            other.touch()
            self.assertEqual(catalog.CATEGORIES, ("Recommended", "Installed"))
            self.assertEqual(catalog.local_choices("Recommended", root), ())
            self.assertIn("raven.setup.installer", catalog.unavailable("Recommended", root))
            default = models / registry.DEFAULT_MODEL
            default.touch()
            self.assertEqual(catalog.local_choices("Recommended", root), (default,))
            first = models / registry.ADVANCED_MODEL
            first.touch()
            # One shard of two: the split model is reported as incomplete and never selectable.
            self.assertEqual(catalog.local_choices("Installed", root), (default, other))
            self.assertEqual(len(catalog.incomplete(root)), 1)
            second = models / registry.ADVANCED_MODEL.replace("00001-of", "00002-of")
            second.touch()
            # Complete large models are listed by file name, with no quality tier.
            self.assertEqual(catalog.local_choices("Installed", root), (default, first, other))
            self.assertEqual(catalog.local_choices("Recommended", root), (default,))
            self.assertEqual(catalog.incomplete(root), ())
        with TemporaryDirectory() as tmp:
            self.assertIn("No complete GGUF", catalog.unavailable("Installed", Path(tmp).resolve()))

    def test_category_render(self):
        text = "".join(t for _, t in selector.category_fragments(80, _ASCII_GLYPHS, 0))
        for category in catalog.CATEGORIES:
            self.assertIn(category, text)
