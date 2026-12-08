"""Temporary live metadata and hardware-only probe; no model weights."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from raven.models import acquisition, advisor_provider
from raven.setup import advisor_setup, assets


@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_HEAD_REF") == "phase-06-model-acquisition", "Live qualification only on Phase 06 CI")
class LiveAcquisitionMetadata(unittest.TestCase):
    def test_public_metadata_and_local_hardware(self):
        row = {"artifact_repo_id": assets.MODEL_REPO,
               "artifact_filename": assets.MODEL_FILE,
               "file_size_bytes": assets.MODEL_SIZE}
        artifact = acquisition.resolve_artifact(row)
        self.assertEqual(artifact.sha256, assets.MODEL_SHA256)
        print({"revision": artifact.revision, "size": artifact.size,
               "hash_matches_pinned_default": True}, flush=True)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(advisor_setup.prepare_advisor(root))
            hw = advisor_provider.observe_hardware(root)
            self.assertGreater(hw["ram_available_bytes"], 0)
            self.assertEqual(hw["os"], "linux")
            print({"hardware_only": hw["cpu"], "available_ram": hw["ram_available_bytes"]}, flush=True)
            self.assertFalse((root / "models").exists())
