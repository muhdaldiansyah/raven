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

    def test_run_is_the_only_root_entry_point(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("*.py")), ["run.py"])

    def test_installer_module_dry_run_from_another_directory(self):
        result = self.invoke("-c", "import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); "
                             "from raven.setup.installer import main; raise SystemExit(main(['--dry-run']))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Qwen3.5-4B-Q4_K_M.gguf", result.stdout)
        self.assertIn(str(ROOT / "models"), result.stdout)
        self.assertNotIn("ddgs", result.stdout)

    def test_help_skips_runtime_and_terminal_imports(self):
        result = self.invoke("-c", f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
from raven.cli import main
try:
    main(["--help"])
except SystemExit as exc:
    assert exc.code == 0
assert not {{"raven.app", "raven.agent", "raven.tui", "raven.engine", "prompt_toolkit"}} & sys.modules.keys()
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--max-tokens", result.stdout)

    def test_application_setup_does_not_reenter_command_line_modules(self):
        result = self.invoke("-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
                             "import raven.app; assert 'raven.setup.installer' not in sys.modules; "
                             "assert 'raven.cli' not in sys.modules")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_web_lookup_has_no_workspace_dependency(self):
        result = self.invoke("-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
                             "import raven.chat.web; assert 'raven.agent' not in sys.modules")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_engine_import_does_not_load_tui_or_optional_dependencies(self):
        result = self.invoke(
            "-c",
            "import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); "
            "import raven.engine.server; "
            "assert 'raven.chat' not in sys.modules and 'raven.agent' not in sys.modules; "
            "assert not any(name == 'raven.tui' or name.startswith('raven.tui.') "
            "for name in sys.modules); "
            "assert 'prompt_toolkit' not in sys.modules; "
            "assert 'ddgs' not in sys.modules",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
