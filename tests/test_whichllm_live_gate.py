"""Temporary, branch-scoped live qualification; not part of the offline suite."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_HEAD_REF") == "phase-01-whichllm-qualification", "Live provider probe only in Phase 01 CI")
class LiveWhichLLMQualification(unittest.TestCase):
    def test_live_cli_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.pop("HF_TOKEN", None)
            env["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
            subprocess.run([sys.executable, "-m", "venv", str(Path(tmp) / "venv")], check=True, timeout=60)
            python = Path(tmp) / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            subprocess.run([str(python), "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                            "--only-binary=:all:", "--no-binary=dbgpu", "--index-url", "https://pypi.org/simple",
                            "whichllm==0.6.10", "dbgpu[fuzz]==2025.12"], check=True, timeout=180, env=env)
            subprocess.run([str(python), "-B", str(ROOT / "qualification/whichllm_probe.py")],
                           check=True, timeout=500, env=env)
