"""Optional advisor setup must not make Raven installation depend on discovery."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

from raven.models import advisor, advisor_cache, advisor_provider
from raven.setup import advisor_setup, installer
from test_advisor import payload, encode


class AdvisorSetupTests(unittest.TestCase):
    def test_cached_profiles_skip_install_and_network(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for profile in advisor_setup.PROFILES:
                advisor_cache.save(advisor.normalize(encode(payload()), profile), root)
            with patch.object(advisor_setup, "_valid_environment", return_value=True), patch.object(advisor_setup, "_install_environment") as install_env, patch.object(
                    advisor_provider, "discover") as discover:
                self.assertTrue(advisor_setup.prepare_advisor(root))
                install_env.assert_not_called()
                discover.assert_not_called()

    def test_cached_profiles_repair_missing_environment_without_discovery(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for profile in advisor_setup.PROFILES:
                advisor_cache.save(advisor.normalize(encode(payload()), profile), root)
            with patch.object(advisor_setup, "_valid_environment", return_value=False), patch.object(
                    advisor_setup, "_install_environment") as install_env, patch.object(
                    advisor_provider, "discover") as discover:
                self.assertTrue(advisor_setup.prepare_advisor(root))
                install_env.assert_called_once_with(root)
                discover.assert_not_called()

    def test_refresh_partial_failure_preserves_previous_cache(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = advisor.normalize(encode(payload()), "fast")
            advisor_cache.save(old, root)
            fresh = advisor.normalize(encode(payload()), "usable")
            with patch.object(advisor_setup, "_valid_environment", return_value=True), patch.object(
                    advisor_provider, "discover", side_effect=[advisor.AdvisorError("offline"), fresh]):
                self.assertFalse(advisor_setup.prepare_advisor(root, force=True))
            self.assertEqual(advisor_cache.load("fast", root), old)
            self.assertEqual(advisor_cache.load("usable", root), fresh)

    def test_dependency_failure_is_optional(self):
        with TemporaryDirectory() as tmp, patch.object(advisor_setup, "_valid_environment", return_value=False), patch.object(
                advisor_setup, "_install_environment", side_effect=subprocess.CalledProcessError(1, "pip")):
            self.assertFalse(advisor_setup.prepare_advisor(Path(tmp)))

    def test_environment_rollback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / advisor_provider.ADVISOR_DIR
            target.mkdir(parents=True)
            marker = target / "old"
            marker.write_text("preserved")
            with patch.object(advisor_setup.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "venv")):
                with self.assertRaises(subprocess.CalledProcessError):
                    advisor_setup._install_environment(root)
            self.assertEqual(marker.read_text(), "preserved")

    def test_cli_skip_dry_run_and_optional_failure(self):
        for args, called in ((["--skip-advisor"], False), (["--dry-run"], False), ([], False),
                             (["--advisor"], True), (["--advisor", "--skip-advisor"], False)):
            with self.subTest(args=args), patch.object(installer, "install"), patch.object(
                    installer, "_install_tui"), patch.object(installer, "_install_search"), patch.object(
                    installer, "prepare_advisor", return_value=False) as prepare, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(installer.main(args), 0)
                self.assertEqual(prepare.called, called)
