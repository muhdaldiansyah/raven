import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

from raven import observations, telemetry as tap
from raven.agent import run_agent_turn


@unittest.skipUnless(os.name == "posix", "Unix socket transport")
class TelemetryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        self.addCleanup(tap.stop)

    def attach(self):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(client.close)
        client.settimeout(2)
        client.connect(str(tap.current.path))
        stream = client.makefile("rb")
        self.addCleanup(stream.close)
        self.assertEqual(json.loads(stream.readline())["event"], "session_started")
        return client, stream

    def test_metadata_and_commands(self):
        self.assertIn("METADATA", tap.command("/debug on"))
        path = tap.current.path
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        tap.emit("x", private={"text": "not public"})
        _, stream = self.attach()
        self.assertNotIn(b"not public", stream.readline())
        self.assertIn("SENSITIVE", tap.command("/debug trace on"))
        self.assertEqual(json.loads(stream.readline())["event"], "capture_changed")
        tap.emit("x", private={"text": "test only"})
        self.assertEqual(json.loads(stream.readline())["private"]["text"], "test only")
        for text in ("Bearer test_only", "api_key=test_only", '{"password":"test_only"}',
                     'token: test_only', "-----BEGIN PRIVATE KEY-----"):
            tap.emit("x", private={"text": text})
            raw = stream.readline()
            self.assertTrue(json.loads(raw)["redacted"])
            self.assertNotIn(b"test_only", raw)
        tap.emit("x", private={"text": "x"*125000})
        self.assertTrue(json.loads(stream.readline())["truncated"])
        tap.command("/debug off")
        self.assertIsNone(tap.current)
        self.assertFalse(path.exists())

    def test_untrusted_input_and_late_attachment(self):
        tap.start("trace")
        client, stream = self.attach()
        tap.emit("x", private={"value": "early"})
        self.assertIn(b"early", stream.readline())
        client.sendall(b'{"command":"ignored"}\n')
        for _ in range(100):
            if not tap.current.connected:
                break
            time.sleep(.01)
        self.assertFalse(tap.current.connected)
        _, stream = self.attach()
        self.assertNotIn(b"early", stream.readline())
        before = tap.current.drops
        tap.emit("invalid", invalid=object())
        tap.emit("ok")
        self.assertEqual(json.loads(stream.readline())["event"], "ok")
        self.assertGreater(tap.current.drops, before)

    def test_slow_reader_cannot_stop_turn(self):
        tap.start("trace")
        self.attach()
        for _ in range(75):
            tap.emit("pressure", private={"data": "a"*90000})
        received = []
        result = run_agent_turn(0, "fixture", "Compute 42 + 18. Integer only.", on_text=received.append)
        self.assertEqual((result.text, received), ("60", ["60"]))
        self.assertLessEqual(tap.current.high, 256)
        with self.assertRaises(KeyboardInterrupt):
            @observations.turn
            def cancel(port, alias, prompt):
                raise KeyboardInterrupt
            cancel(1, "", "cancel")
        self.assertEqual(tap.scope.turn, 0)

    def test_unsafe_socket_folder_fails_closed(self):
        (self.home/".tarsier").symlink_to(self.home)
        tap.start()
        self.assertIsNone(tap.current)
        self.assertFalse((self.home/"run").exists())
