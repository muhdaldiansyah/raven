"""Temporary real provider screening experiment for Phase 03."""
from collections import Counter
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from raven.models import advisor_provider, recommendation


@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_HEAD_REF") == "phase-03-recommendation-policy", "Live qualification only on Phase 03 CI")
class LiveRecommendation(unittest.TestCase):
    def test_provider_policy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            envdir = root / advisor_provider.ADVISOR_DIR
            envdir.parent.mkdir()
            subprocess.run([sys.executable, "-m", "venv", str(envdir)], check=True, timeout=60)
            py = advisor_provider.provider_python(root)
            subprocess.run([str(py), "-m", "pip", "--isolated", "install",
                            "--disable-pip-version-check", "--only-binary=:all:",
                            "--no-binary=dbgpu", "--index-url", "https://pypi.org/simple",
                            "whichllm==0.6.10", "dbgpu[fuzz]==2025.12"], check=True, timeout=180)
            for category, profile in recommendation.PROFILE.items():
                doc = advisor_provider.discover(profile, root)
                result = recommendation.select(doc, category, runtime_mode="cpu",
                    disk_free_bytes=shutil.disk_usage(root).free)
                self.assertLessEqual(len(result.recommendations), 10)
                self.assertEqual(result.hardware_status, "snapshot_only")
                for rec in result.recommendations:
                    self.assertTrue(rec.verification_required)
                    self.assertFalse(rec.candidate["split_gguf"])
                    self.assertGreaterEqual(rec.candidate["estimated_tok_per_sec"], recommendation.MIN_SPEED[category])
                print({"category": category, "provider_rows": len(doc["models"]),
                       "selected": len(result.recommendations), "reasons": dict(Counter(r for _, r in result.rejected)),
                       "top": [(r.candidate["model_id"], r.candidate["estimated_tok_per_sec"], r.candidate["quality_score"]) for r in result.visible]}, flush=True)
