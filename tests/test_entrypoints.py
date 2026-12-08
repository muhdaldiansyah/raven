"""CLI and import smoke checks for the modular source layout."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class EntryPointTests(unittest.TestCase):
    def invoke(self, *args):
        with TemporaryDirectory() as cwd:
            return subprocess.run(
                [sys.executable, "-B", *args], cwd=cwd,
                text=True, capture_output=True, timeout=15,
            )

    def test_run_help_from_another_directory(self):
        result = self.invoke(str(ROOT / "run.py"), "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--max-tokens", result.stdout)

    def test_install_dry_run_from_another_directory(self):
        result = self.invoke(str(ROOT / "install.py"), "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Qwen3.5-4B-Q4_K_M.gguf", result.stdout)
        self.assertIn(str(ROOT / "models"), result.stdout)
        self.assertIn("ddgs==9.16.1", result.stdout)

    def test_engine_import_does_not_load_tui_or_optional_dependencies(self):
        result = self.invoke(
            "-c",
            "import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); "
            "import raven.engine.server; "
            "assert not any(name == 'raven.tui' or name.startswith('raven.tui.') "
            "for name in sys.modules); "
            "assert 'prompt_toolkit' not in sys.modules; "
            "assert 'ddgs' not in sys.modules",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
