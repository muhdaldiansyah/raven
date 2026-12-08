"""Temporary real-provider integration test; only executed on this PR's CI."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from raven.models import advisor_cache, advisor_provider


@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_HEAD_REF") == "phase-02-model-advisor", "Live qualification only on Phase 02 CI")
class LiveAdvisorIntegration(unittest.TestCase):
    def test_real_provider_adapter_and_cache(self):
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
            for profile in ("usable", "fast"):
                doc = advisor_provider.discover(profile, root)
                advisor_cache.save(doc, root)
                self.assertEqual(advisor_cache.load(profile, root), doc)
                self.assertGreater(len(doc["models"]), 0)
                print({"profile": profile, "normalized": len(doc["models"]),
                       "rejected": doc["rejected_rows"],
                       "index_built_at": doc["data"]["built_at"],
                       "split_rows": sum(row["split_gguf"] for row in doc["models"])}, flush=True)
