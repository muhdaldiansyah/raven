"""Default / Advanced / Custom hierarchy: selection, preservation and fallback."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven import errors
from raven.engine.server import RunningServer
from raven.engine import control, profiles
from raven.models import manager as model_manager, registry
from raven.setup import assets
from raven.tui import catalog, selector

SHARD2 = registry.ADVANCED_MODEL.replace("00001-of", "00002-of")
ROOT = Path(__file__).resolve().parent.parent


def gguf(path):
    path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + bytes(16))


class HierarchyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        self.models = self.root / "models"
        self.models.mkdir()

    def install(self, *names):
        for name in names:
            gguf(self.models / name)

    def advanced(self):
        self.install(registry.ADVANCED_MODEL, SHARD2)

    def test_installer_model_is_the_default(self):
        self.assertEqual(assets.MODEL_FILE, registry.DEFAULT_MODEL)

    def test_fresh_install_selects_default(self):
        self.install(registry.DEFAULT_MODEL)
        self.assertEqual(registry._load_model_settings(), registry.ModelSettings(registry.DEFAULT_MODEL, "off"))

    def test_default_wins_when_both_installed_without_preference(self):
        self.install(registry.DEFAULT_MODEL, "Custom.gguf")
        self.advanced()
        self.assertEqual(registry._load_model_settings().model, registry.DEFAULT_MODEL)
        self.assertEqual(registry.inspect_models().name, registry.DEFAULT_MODEL)

    def test_advanced_alone_is_never_selected_automatically(self):
        self.advanced()
        self.assertIsNone(registry._load_model_settings())
        self.assertIsNone(registry.inspect_models())
        # Explicit selection still works.
        self.assertEqual(registry.inspect_models(model_name=registry.ADVANCED_MODEL).name, registry.ADVANCED_MODEL)

    def test_ora_picker_defaults_to_reasoning_but_keeps_active_mode(self):
        picker = selector.ModelPicker(Mock(settings=registry.ModelSettings(registry.DEFAULT_MODEL)))
        picker.choices = (Path(registry.ADVANCED_MODEL), Path("Custom.gguf"))
        picker.move(0)
        self.assertEqual(picker.mode, "on")
        picker.move(1)
        self.assertEqual(picker.mode, "off")
        picker.manager.settings = registry.ModelSettings(registry.ADVANCED_MODEL, "off")
        picker.move(-1)
        self.assertEqual(picker.mode, "off")

    def test_saved_selections_and_reasoning_are_preserved(self):
        self.install(registry.DEFAULT_MODEL, "Custom.gguf")
        self.advanced()
        for name, reasoning in ((registry.ADVANCED_MODEL, "on"), (registry.DEFAULT_MODEL, "auto"),
                                ("Custom.gguf", "off")):
            with self.subTest(name=name):
                registry._save_model_settings(registry.ModelSettings(name, reasoning))
                self.assertEqual(registry._load_model_settings(), registry.ModelSettings(name, reasoning))

    def test_legacy_config_schema_needs_no_migration(self):
        self.install(registry.DEFAULT_MODEL)
        self.advanced()
        path = self.root / registry._MODEL_CONFIG
        path.parent.mkdir()
        path.write_text('{"model": "%s", "reasoning": "auto"}' % registry.ADVANCED_MODEL)
        self.assertEqual(registry._load_model_settings(), registry.ModelSettings(registry.ADVANCED_MODEL, "auto"))

    def test_incomplete_large_model_is_reported_not_listed(self):
        self.install(registry.DEFAULT_MODEL)
        self.install(registry.ADVANCED_MODEL)
        self.assertNotIn(registry.ADVANCED_MODEL, [p.name for p in catalog.local_choices("Installed")])
        self.assertTrue(any(item.startswith(registry.ADVANCED_MODEL) for item in catalog.incomplete()))
        with self.assertRaisesRegex(errors.RavenError, "incomplete"):
            registry.find_artifact(registry.ADVANCED_MODEL)

    def test_selector_categories_carry_no_quality_tier(self):
        self.assertEqual(catalog.CATEGORIES, ("Recommended", "Installed"))
        for text in catalog.DESCRIPTIONS:
            self.assertNotRegex(text, "(?i)advanced|demanding|intelligence|better")


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        (self.root / "models").mkdir()
        for name in (registry.DEFAULT_MODEL, registry.ADVANCED_MODEL, SHARD2):
            gguf(self.root / "models" / name)

    def run_with(self, failing, offer, saved=registry.ADVANCED_MODEL):
        started = []
        if saved:
            registry._save_model_settings(registry.ModelSettings(saved))

        @contextmanager
        def launch(lock, *, settings, **kwargs):
            started.append(settings.model)
            if settings.model in failing:
                raise errors.RavenError(f"{settings.model} failed")
            yield RunningServer((1, "alias", Mock(), "label"), profiles.for_settings(settings))
        with patch.object(model_manager, "_managed_server_locked", side_effect=launch), \
                patch.object(model_manager, "_runtime_capabilities", return_value=control.ModelCapabilities()):
            try:
                with model_manager.managed_models(offer_default=offer) as manager:
                    return started, manager.settings.model, None
            except errors.RavenError as error:
                return started, None, str(error)

    def test_default_failure_never_offers_recursive_fallback(self):
        asked = []
        started, _, error = self.run_with({registry.DEFAULT_MODEL}, lambda e: asked.append(e) or True,
                                          saved=registry.DEFAULT_MODEL)
        self.assertEqual((started, asked), ([registry.DEFAULT_MODEL], []))
        self.assertIn("raven.setup.installer", error)
        self.assertIn("--force", error)

    def test_advanced_failure_then_default_failure_does_not_loop(self):
        asked = []
        started, _, error = self.run_with({registry.ADVANCED_MODEL, registry.DEFAULT_MODEL},
                                          lambda e: asked.append(e) or True)
        self.assertEqual(started, [registry.ADVANCED_MODEL, registry.DEFAULT_MODEL])
        self.assertEqual(len(asked), 1)
        self.assertIsNotNone(error)

    def test_advanced_failure_with_default_missing_explains_recovery(self):
        (self.root / "models" / registry.DEFAULT_MODEL).unlink()
        asked = []
        started, _, error = self.run_with({registry.ADVANCED_MODEL}, lambda e: asked.append(e) or True)
        self.assertEqual((started, asked), ([registry.ADVANCED_MODEL], []))
        self.assertIn("Default model is not installed", error)

    def test_advanced_starts_when_explicitly_selected(self):
        started, active, error = self.run_with(set(), None)
        self.assertEqual((started, active, error), ([registry.ADVANCED_MODEL], registry.ADVANCED_MODEL, None))

    def test_no_saved_selection_starts_default_not_advanced(self):
        started, active, _ = self.run_with(set(), None, saved=None)
        self.assertEqual((started, active), ([registry.DEFAULT_MODEL], registry.DEFAULT_MODEL))


class DocumentationTests(unittest.TestCase):
    def test_no_automatic_advanced_download_and_no_fast_category(self):
        for module in (ROOT / "raven/setup").glob("*.py"):
            self.assertNotIn("Qwen4", module.read_text(), module.name)
        readme = (ROOT / "README.md").read_text()
        self.assertNotIn("**Fast**", readme)
        self.assertNotIn("**Advanced**", readme)  # retired quality tier
        self.assertIn("Qwen3.5-4B", readme)


if __name__ == "__main__":
    unittest.main()
