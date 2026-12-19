"""Small portable checks for the clean installation and Windows CI lane."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from raven.agent.calculations import _unchanged
from raven.agent.shell import run_shell_command
from raven.agent.workspace import Workspace, WorkspaceError
from raven.engine.process import _attach_windows_job, _close_windows_job, _stop
from raven.errors import RavenError
from raven.models.registry import ModelSettings, _load_model_settings, _save_model_settings
from raven.owner.store import Store
from raven.paths import _executable_path, workspace_lock
from raven.setup.assets import platform_asset


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="raven café "))).resolve()
        self.workspace = Workspace(self.root)

    def test_lock_model_discovery_and_local_state(self):
        self.assertEqual(_executable_path().name, platform_asset()[3])
        models = self.root / "models"
        models.mkdir()
        settings = ModelSettings("my model.gguf")
        (models / settings.model).touch()
        with workspace_lock(self.root):
            with self.assertRaises(RavenError), workspace_lock(self.root):
                self.fail("second session admitted")
            _save_model_settings(settings, self.root)
        with workspace_lock(self.root):
            self.assertEqual(_load_model_settings(self.root), settings)

    def test_sqlite_close_and_reopen(self):
        home = self.root / "profile #1"
        store = Store(home)
        entry = store.save("private", "fact", "colour", "blue")
        self.assertEqual(Store(home).records("private")[0]["id"], entry)
        store.path.rename(home / "closed.sqlite3")

    def test_native_files_retain_crlf_and_reject_traversal(self):
        target = self.root / "a b.txt"
        target.write_bytes(b"first\r\nnext\r\n")
        self.assertTrue(self.workspace.read_file(target.name).ok)
        self.assertTrue(self.workspace.edit_file(target.name, "first", "changed").ok)
        self.assertEqual(target.read_bytes(), b"changed\r\nnext\r\n")
        self.assertEqual(self.workspace.last_fingerprint(target.name), self.workspace.fingerprint(target.name))
        deleted = self.workspace.delete_file(target.name)
        self.assertTrue(deleted.ok, deleted.error)
        self.assertFalse(target.exists())
        for path in ("../outside.txt", ".git/config", ".env"):
            with self.assertRaises(WorkspaceError):
                self.workspace.resolve_path(path, allow_missing=True, for_write=True)

    def test_result_freshness_matches_the_read_measurement(self):
        # A result ID is current only while its file is the version query_csv measured.
        target = self.root / "jan.csv"
        target.write_bytes(b"amount\r\n1.5\r\n")
        fingerprint = self.workspace.fingerprint(target.name)
        self.assertTrue(_unchanged(self.workspace, target.name, fingerprint))
        target.write_bytes(b"amount\r\n2.5\r\n")
        self.assertFalse(_unchanged(self.workspace, target.name, fingerprint))
        # Simulate a filesystem reporting identical metadata for both writes.
        current = self.workspace.fingerprint(target.name)
        same_metadata = (*current[:-1], fingerprint[-1])
        self.assertFalse(_unchanged(self.workspace, target.name, same_metadata))
        target.unlink()
        self.assertFalse(_unchanged(self.workspace, target.name, fingerprint))

    def test_external_change_after_publication_blocks_deletion(self):
        target = self.root / "notes.txt"
        target.write_bytes(b"first")
        self.assertTrue(self.workspace.read_file(target.name).ok)
        self.assertTrue(self.workspace.edit_file(target.name, "first", "second").ok)
        target.write_bytes(b"edited")
        result = self.workspace.delete_file(target.name)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "STALE_FILE")
        self.assertEqual(target.read_bytes(), b"edited")

    @unittest.skipUnless(os.name == "nt", "Windows path semantics")
    def test_windows_aliases(self):
        for path in ("C:relative", r"\rooted", "note.txt:extra", ".env.", ".git /config"):
            with self.assertRaises(WorkspaceError, msg=path):
                self.workspace.resolve_path(path, allow_missing=True, for_write=True)

    def test_child_cleanup(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(_stop, child)
        job = _attach_windows_job(child)
        if os.name == "nt":
            self.assertIsNotNone(job)
            _close_windows_job(job)
        else:
            _stop(child)
        self.assertIsNotNone(child.wait(timeout=5))

    def test_shell_cancel_and_reuse(self):
        (self.root / "wait.py").write_text("import time\ntime.sleep(60)\n")
        cancel = threading.Event()
        timer = threading.Timer(0.4, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaises(KeyboardInterrupt):
            run_shell_command(self.workspace, f'"{sys.executable}" wait.py', cancel_event=cancel, timeout_seconds=5)
        result = run_shell_command(self.workspace, "echo ready")
        self.assertTrue(result.ok, result.error)
        self.assertIn("ready", result.output)

    def test_quoted_shell_paths_and_arguments(self):
        (self.root / "my script.py").write_text("import sys\nprint(repr(sys.argv[1:]))\n")
        result = run_shell_command(self.workspace, f'"{sys.executable}" "my script.py" "tea & coffee"')
        self.assertTrue(result.ok, result.error)
        self.assertIn("['tea & coffee']", result.output)
