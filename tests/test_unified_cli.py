"""Run the public CLI without extras. Exercise an actual private Unix socket."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from raven import telemetry
from raven.cli import main
from raven.paths import workspace_lock

RUN = [sys.executable, "-S", "-B", str(Path(__file__).resolve().parents[1] / "run.py")]


class UnifiedTests(unittest.TestCase):
    def test_help_without_extras(self):
        for command in ("monitor", "debug", "debug neural-replay", "evaluate", "research"):
            result = subprocess.run([*RUN, *command.split(), "--help"], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"usage:", result.stdout)

    @unittest.skipUnless(os.name == "posix", "Historical harness uses Unix resource metrics")
    def test_controlled_panels(self):
        for panel, count in (("v3", 11), ("v4", 24), ("v5", 20)):
            raw = subprocess.check_output([*RUN, "evaluate", panel], timeout=40)
            rows = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(rows), count)
            for row in rows:
                self.assertTrue(row["criterion_met" if panel == "v3" else "passed"], row)

    def test_prompt_escape(self):
        with patch("raven.app.run", return_value=0) as run, patch.dict(os.environ, RAVEN_MONITOR="off"):
            for args in (["--", "monitor"], ["--max-tokens", "10", "debug"], ["evaluate this"]):
                self.assertEqual(main(args), 0)
                self.assertEqual(run.call_args.args[0].prompt, args[-1])

    def test_research_cannot_overlap_runtime(self):
        with workspace_lock():
            result = subprocess.run([*RUN, "research", "orientation"], capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"already running", result.stderr)

    @unittest.skipUnless(os.name == "posix", "Unix sockets")
    def test_metadata_record_and_offline_replay(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as home, patch.dict(os.environ, HOME=home):
            telemetry.start("trace")
            try:
                sid = telemetry.current.session
                child = subprocess.Popen([*RUN, "monitor", "--session", sid, "--record", "--verbose"],
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    for _ in range(200):
                        if telemetry.current.connected:
                            break
                        time.sleep(.01)
                    self.assertTrue(telemetry.current.connected)
                    telemetry.emit("inference_requested", "runtime", private={"text": "hidden-test"})
                    telemetry.stop()
                    out, err = child.communicate(timeout=6)
                    self.assertEqual(child.returncode, 0, err)
                    self.assertNotIn(b"hidden-test", out)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
            finally:
                telemetry.stop()
            log = Path(home, ".tarsier", "sessions", sid + ".jsonl")
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("hidden-test", log.read_text())
            replay = subprocess.check_output([*RUN, "replay", "--session", sid, "--speed", "0",
                                              "--trace", "--json"], timeout=6)
            events = [json.loads(line)["event"] for line in replay.splitlines()]
            self.assertEqual(events.count("inference_requested"), 1)
            self.assertNotIn(b"hidden-test", replay)
