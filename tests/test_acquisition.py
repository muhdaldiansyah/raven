"""Artifact identity, GGUF screening and no-overwrite acquisition tests."""
from copy import deepcopy
import hashlib
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from raven.errors import RavenError
from raven.models import acquisition as acq, advisor, advisor_cache, gguf, recommendation
from raven.tui import selector
from raven.glyphs import _ASCII_GLYPHS
from test_advisor import payload, encode


def string(value):
    raw = value.encode()
    return struct.pack("<Q", len(raw)) + raw


def model_bytes(arch="qwen35", context=8192, split=1):
    entries = [("general.architecture", 8, string(arch)),
               (arch + ".context_length", 4, struct.pack("<I", context)),
               ("split.count", 4, struct.pack("<I", split))]
    return b"GGUF" + struct.pack("<IQQ", 3, 1, len(entries)) + b"".join(
        string(key) + struct.pack("<I", kind) + data for key, kind, data in entries
    ) + b"fake-tensor-payload"


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.raw = model_bytes()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.row = {"artifact_repo_id": "org/model", "artifact_filename": "model.gguf",
                    "file_size_bytes": len(self.raw)}
        self.doc = {"id": "org/model", "private": False, "gated": False, "sha": "a"*40,
                    "siblings": [{"rfilename": "model.gguf", "size": len(self.raw),
                                  "lfs": {"sha256": self.digest, "size": len(self.raw)}}]}
        self.artifact = acq.resolve_artifact(self.row, fetch=lambda _: self.doc)

    def test_resolution_requires_exact_identity_size_digest(self):
        self.assertEqual(self.artifact.url, "https://huggingface.co/org/model/resolve/" + "a"*40 + "/model.gguf")
        for key, value in (("private", True), ("gated", "auto"), ("sha", "main"),
                           ("id", "other/model"), ("siblings", [])):
            doc = dict(self.doc, **{key: value})
            with self.subTest(key=key), self.assertRaises(RavenError):
                acq.resolve_artifact(self.row, fetch=lambda _: doc)
        for change in ({"size": 1}, {"sha256": "bad"}):
            doc = deepcopy(self.doc)
            doc["siblings"][0]["lfs"].update(change)
            with self.assertRaises(RavenError):
                acq.resolve_artifact(self.row, fetch=lambda _: doc)
        with self.assertRaises((ValueError, RavenError)):
            acq.resolve_artifact(dict(self.row, artifact_filename="../evil.gguf"), fetch=lambda _: self.doc)

    def test_bounded_gguf_screen(self):
        target = self.root / "model.gguf"
        target.write_bytes(self.raw)
        self.assertEqual(gguf.screen(target), "qwen35")
        for data in (model_bytes("qwen4exp"), model_bytes(context=4096),
                     model_bytes(split=2), self.raw[:30], b"not GGUF",
                     b"GGUF"+struct.pack("<IQQ", 3, 1, gguf.MAX_KEYS+1)):
            target.write_bytes(data)
            with self.subTest(data=data[:30]), self.assertRaises(RavenError):
                gguf.screen(target)

    def fake_download(self, url, target, sha, size, **kwargs):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.raw)
        return target

    def test_publish_after_verification_and_reuse_no_overwrite(self):
        with patch.object(acq, "_download", side_effect=self.fake_download) as download, patch.object(
                acq.shutil, "disk_usage", return_value=type("Disk", (), {"free": 10**10})()):
            path = acq.acquire_file(self.artifact, self.root)
            self.assertEqual(path.parent, self.root / "models")
            self.assertEqual(path.read_bytes(), self.raw)
            self.assertEqual(acq.acquire_file(self.artifact, self.root), path)
            self.assertEqual(download.call_count, 1)
            path.write_bytes(b"custom")
            with self.assertRaises(RavenError):
                acq.acquire_file(self.artifact, self.root)
            self.assertEqual(path.read_bytes(), b"custom")
            self.assertEqual(download.call_count, 1)

    def test_corrupt_transfer_not_published(self):
        def bad(url, target, *args, **kwargs):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"bad")
        with patch.object(acq, "_download", side_effect=bad), patch.object(
                acq.shutil, "disk_usage", return_value=type("Disk", (), {"free": 10**10})()):
            with self.assertRaises(RavenError):
                acq.acquire_file(self.artifact, self.root)
        self.assertFalse((self.root / "models").exists())

    def test_no_consent_no_io_and_cancel_before_publish(self):
        with patch.object(acq.advisor_cache, "load") as load:
            with self.assertRaises(RavenError):
                acq.acquire_recommendation(None, self.root)
            load.assert_not_called()
        cancel = Event()
        with patch.object(acq, "_download", side_effect=self.fake_download), patch.object(
                acq.shutil, "disk_usage", return_value=type("Disk", (), {"free": 10**10})()):
            with self.assertRaises(KeyboardInterrupt):
                acq.acquire_file(self.artifact, self.root, cancel=cancel, before_publish=cancel.set)
        self.assertFalse((self.root / "models").exists())

    def test_policy_recheck_and_confirmation_render(self):
        doc = payload()
        snap = advisor.normalize(encode(doc), "fast")
        advisor_cache.save(snap, self.root)
        rec = recommendation.select(snap, "fast", runtime_mode="cpu", disk_free_bytes=20_000_000_000).visible[0]
        text = "".join(t for _, t in selector.confirmation_fragments(80, _ASCII_GLYPHS, rec))
        self.assertIn("Press Y", text)
        self.assertIn("Expected size:", text)
        current = deepcopy(snap["hardware"])
        current["cpu"] = "Different CPU"
        with patch.object(acq.advisor_provider, "command", return_value=["--cpu-only"]), patch.object(
                acq.advisor_provider, "observe_hardware", return_value=current), patch.object(
                acq, "resolve_artifact") as resolve, patch.object(acq.shutil, "disk_usage",
                return_value=type("Disk", (), {"free": 20_000_000_000})()):
            with self.assertRaises(RavenError):
                acq.acquire_recommendation(rec, self.root, confirmed=True)
            resolve.assert_not_called()

    def test_fresh_hardware_command(self):
        with patch.object(acq.advisor_provider, "_run_provider", return_value=encode(payload())) as run:
            self.assertEqual(acq.advisor_provider.observe_hardware(self.root)["cpu"], "CPU")
            args = run.call_args.args[0]
            self.assertIn("hardware", args)
            self.assertNotIn("--speed", args)
            self.assertNotIn("--top", args)
