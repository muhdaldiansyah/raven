"""Temporary Linux installer qualification, removed after recording results."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.models import advisor_cache
from raven.setup import advisor_setup


@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_HEAD_REF") == "phase-04-installer-integration", "Live qualification only on Phase 04 CI")
class LiveAdvisorSetup(unittest.TestCase):
    def test_real_environment_and_cache_reuse(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(advisor_setup.prepare_advisor(root))
            self.assertTrue(advisor_setup._valid_environment(root))
            for profile in advisor_setup.PROFILES:
                data = advisor_cache.load(profile, root)
                self.assertIsNotNone(data)
                print({"profile": profile, "rows": len(data["models"]), "rejected": data["rejected_rows"]}, flush=True)
            with patch.object(advisor_setup.advisor_provider, "discover", side_effect=AssertionError("unexpected discovery")), patch.object(advisor_setup, "_install_environment", side_effect=AssertionError("unexpected reinstall")):
                self.assertTrue(advisor_setup.prepare_advisor(root))
            self.assertFalse((root / "models").exists())
            self.assertFalse((root / "bin").exists())
