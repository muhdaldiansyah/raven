"""Offline coverage for verified edits through Raven's real workspace and command runner."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.agent.harness import compact_turn_messages
from raven.agent.loop import format_committed_reply
from raven.agent.python_checks import check_python
from raven.agent.registry import ToolResult
from raven.agent.verification import VerificationTurn
from raven.agent.verification_result import CheckReport, Measurement, compare, interpret
from raven.engine.stream import ToolCall, _StreamOutcome

VERIFY = """from pathlib import Path
import json
value = int(Path('app.txt').read_text().split()[0])
print(json.dumps({'checks': {'control': 'PASS' if value >= 0 else 'FAIL',
                            'target': 'PASS' if value >= 3 else 'FAIL'},
                  'measurements': {'score': value}, 'diagnostic': 'app.txt:1: target at least 3'}))
raise SystemExit(0 if value >= 3 else 1)
"""


def command(*args):
    argv = [sys.executable, *map(str, args)]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def tool(name, **args):
    return _StreamOutcome("", "tool_calls", None, None, None,
                          tool_calls=(ToolCall("call", name, json.dumps(args)),))


class VerifiedFeedbackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.target = self.root / "app.txt"
        self.target.write_bytes(b"1 initial\n")
        self.agent = build_agent_session(self.root)
        self.requests = []
        self.agent.workspace.read_file("app.txt")

    def approve(self, request):
        self.requests.append(request)
        return AuthorizationDecision(True)

    def configure(self, **overrides):
        script = self.root / "checker.py"
        script.write_text(VERIFY, encoding="utf-8")
        config = {"command": command("-I", "-B", script), "paths": ["app.txt"], "report": "json",
                  "measurements": {"score": {"direction": "increase"}}}
        (self.root / ".raven-verify.json").write_text(json.dumps(config | overrides), encoding="utf-8")

    def turn(self, authorize=None, cancel=None):
        return VerificationTurn(self.agent.workspace, self.agent.ledger, time.monotonic() + 10,
                                authorize or self.approve, cancel)

    def edit(self, turn, old="1", new="2", authorizer=None):
        return self.agent.registry.dispatch(
            "edit_file", json.dumps({"path": "app.txt", "old_text": old, "new_text": new}),
            authorizer=authorizer or self.approve, cancel_event=turn.cancel, apply_change=turn.apply,
            ledger=self.agent.ledger, workspace_root=str(self.root),
        )[0]

    def test_identical_edit_and_byte_identical_overwrite_do_not_touch_file(self):
        before = self.target.stat()
        turn = self.turn()
        self.assertEqual(self.edit(turn, new="1").code, "NO_CHANGE")
        same = self.agent.workspace.write_file("app.txt", "1 initial\n", overwrite=True, apply=turn.apply)
        self.assertEqual(same.code, "NO_CHANGE")
        self.assertEqual(self.target.stat().st_ino, before.st_ino)
        self.assertEqual(self.target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual([request.tool_name for request in self.requests], ["edit_file"])
        self.assertEqual(turn.final_status(), ("", False, False))

    def test_edit_diagnostics_bounded_and_never_apply_fuzzy_matches(self):
        ws = self.agent.workspace
        self.target.write_text("   first_function(x=1):\n" + ("a" * 25000) + "\n111\n", encoding="utf-8")
        ws.read_file("app.txt")
        missing = ws.edit_file("app.txt", "first_function(x=2):", "updated")
        self.assertEqual(missing.code, "TARGET_NOT_FOUND")
        self.assertIn("1:    first_function", missing.output)
        self.assertLess(len(missing.output), 600)
        self.assertEqual(ws.edit_file("app.txt", "11", "99").code, "AMBIGUOUS_MATCH")
        self.assertEqual(ws.edit_file("app.txt", "unknown", "first_function").code, "REPLACEMENT_PRESENT")
        self.assertEqual(ws.edit_file("absent", "a", "b").code, "FILE_NOT_FOUND")
        self.assertEqual(ws.edit_file("app.txt", "", "b").code, "INVALID_EDIT")

    def test_replaced_inode_with_same_contents_is_stale(self):
        previous = self.target.stat()
        replacement = self.root / "replacement"
        replacement.write_bytes(self.target.read_bytes())
        os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        replacement.replace(self.target)
        self.assertEqual(self.edit(self.turn()).code, "STALE_FILE")

    @unittest.skipIf(check_python("probe.py", b"x = 1\n").names == "NOT_RUN", "optional Pyflakes analyzer not installed")
    def test_pyflakes_resolves_comprehension_and_closure_and_detects_undefined_names(self):
        valid = b"def outer(offset):\n    def inner(values):\n        return [value + offset for value in values]\n    return inner\n"
        self.assertEqual(check_python("app.py", valid).names, "PASS")
        unknown = check_python("app.py", b"return_value = missing\n")
        self.assertEqual(unknown.names, "FAIL")
        self.assertIn("undefined name", unknown.findings[0].message)
        local = check_python("app.py", b"x = 2\ndef f():\n    print(x)\n    x = 3\n")
        self.assertEqual(local.names, "FAIL")
        self.assertIn("before assignment", local.findings[0].message)

    def test_pinned_pyflakes_from_setup_is_loaded_from_the_workspace(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            package = root / ".raven/pyflakes-3.4.0/pyflakes"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "messages.py").write_text("class UndefinedName: pass\nclass UndefinedLocal: pass\n")
            (package / "checker.py").write_text(
                "class Checker:\n    def __init__(self, tree, filename):\n        self.messages = []\n")
            saved = {k: v for k, v in sys.modules.items() if k.split(".")[0] == "pyflakes"}
            with (patch("raven.paths._ROOT", root), patch.object(sys, "path", list(sys.path)),
                  patch.dict(sys.modules, {k: None for k in saved})):
                for name in saved:
                    del sys.modules[name]
                result = check_python("app.py", b"x = 1\n")
                self.assertTrue(sys.modules["pyflakes"].__file__.startswith(str(package)))
                for name in [k for k in sys.modules if k.split(".")[0] == "pyflakes"]:
                    del sys.modules[name]
        self.assertEqual(result.names, "PASS")

    def test_compile_and_import_restrictions_and_missing_analyzer(self):
        self.assertEqual(check_python("app.py", b"return 1\n").syntax, "FAIL")
        imports = check_python("app.py", b"import os, forbidden\nfrom . import sibling\n", frozenset())
        self.assertEqual(imports.imports, "FAIL")
        self.assertIn("forbidden", imports.findings[-1].message)
        with patch.dict(sys.modules, {"pyflakes": None}):
            absent = check_python("app.py", b"x = 1\n")
        self.assertEqual((absent.syntax, absent.names), ("PASS", "NOT_RUN"))

    def test_missing_verifier_and_irrelevant_scope(self):
        for configured in (False, True):
            with self.subTest(configured=configured):
                if configured:
                    self.configure(paths=["other/*"])
                result = self.edit(self.turn(), old="initial" if not configured else "intermediate",
                                   new="intermediate" if not configured else "final")
                self.assertIn("Verification: NOT_RUN", result.output)
        self.assertEqual([request.tool_name for request in self.requests], ["edit_file", "edit_file"])

    def test_compare_improvement_and_passing_controls(self):
        self.configure()
        result = self.edit(self.turn(), new="3")
        self.assertTrue(result.source_changed)
        self.assertIn("control: PASS -> PASS", result.output)
        self.assertIn("target: FAIL -> PASS", result.output)
        self.assertIn("score: 1 -> 3", result.output)
        self.assertIn("Progress: IMPROVED", result.output)

    def test_neutral_edit_kept_and_later_regression_rejected_in_same_turn(self):
        self.configure(acceptance="reject_regressions")
        unrelated = self.root / "keep.txt"
        unrelated.write_bytes(b"user content")
        turn = self.turn()
        neutral = self.edit(turn, old="initial", new="intermediate")
        self.assertTrue(neutral.ok)
        self.assertIn("Progress: UNCHANGED", neutral.output)
        before = self.target.stat()
        regression = self.edit(turn, new="-1")
        self.assertEqual(regression.effect_status, "rejected")
        self.assertIn("Progress: REGRESSED", regression.output)
        self.assertIn("control: PASS -> FAIL", regression.output)
        self.assertEqual(self.target.read_bytes(), b"1 intermediate\n")
        self.assertEqual(self.target.stat().st_ino, before.st_ino)
        self.assertEqual(unrelated.read_bytes(), b"user content")
        self.assertEqual(turn.project.checks["control"], "PASS")

    def test_syntax_regression_in_reject_policy_preserves_existing_file(self):
        self.configure(acceptance="reject_regressions", paths=["*.py"])
        source = self.root / "app.py"
        source.write_bytes(b"x = 1\n")
        self.agent.workspace.read_file(source.name)
        result = self.agent.workspace.edit_file(source.name, "x = 1", "return 1", apply=self.turn().apply)
        self.assertEqual(result.effect_status, "rejected")
        self.assertIn("Syntax: FAIL", result.output)
        self.assertIn("app.py:1", result.output)
        self.assertEqual(source.read_bytes(), b"x = 1\n")
        self.assertEqual(self.requests, [])

    def test_external_change_during_verification_cannot_be_overwritten(self):
        self.configure(acceptance="reject_regressions")
        turn = self.turn()
        original = turn._staged

        def staged(*args):
            report = original(*args)
            if args[-1] == b"3 initial\n":
                self.target.write_bytes(b"7 external\n")
            return report

        with patch.object(turn, "_staged", side_effect=staged):
            response = self.edit(turn, new="3")
        self.assertEqual(response.code, "STALE_FILE")
        self.assertEqual(self.target.read_bytes(), b"7 external\n")

    def test_verification_in_observe_mode_detects_source_modified_by_command(self):
        self.configure(command=command("-c", "from pathlib import Path; Path('app.txt').write_text('7 external')"),
                       report="exit", measurements={})
        result = self.edit(self.turn())
        self.assertEqual(result.code, "STALE_FILE")
        self.assertEqual(self.target.read_text(), "7 external")

    def test_regression_evidence_survives_concurrent_external_change(self):
        self.configure(acceptance="reject_regressions")
        turn = self.turn()
        original = turn._staged

        def staged(*args):
            report = original(*args)
            if args[-1] == b"-1 initial\n":
                self.target.write_bytes(b"7 external\n")
            return report

        with patch.object(turn, "_staged", side_effect=staged):
            response = self.edit(turn, new="-1")
        self.assertEqual(response.effect_status, "rejected")
        self.assertIn("changed externally", response.error)
        self.assertIn("Progress: REGRESSED", response.output)
        self.assertEqual(self.target.read_bytes(), b"7 external\n")
        self.assertEqual(turn.project.status, "NOT_RUN")

    def test_timeout_is_inconclusive_and_neutral_source_remains(self):
        self.configure(command=command("-c", "import time; time.sleep(5)"), timeout_seconds=1,
                       report="exit", measurements={}, acceptance="reject_regressions")
        result = self.edit(self.turn())
        self.assertTrue(result.source_changed)
        self.assertIn("Verification: TIMEOUT", result.output)
        self.assertIn("Progress: UNKNOWN", result.output)
        self.assertTrue(any(effect.status == "uncertain" for effect in self.agent.ledger.snapshot()))

    def test_cancellation_terminates_verifier_and_prevents_staged_publication(self):
        marker = self.root / "started"
        self.configure(command=command("-c", f"from pathlib import Path; import time; "
                                              f"Path({str(marker)!r}).touch(); time.sleep(10)"),
                       report="exit", measurements={}, acceptance="reject_regressions")
        cancel = threading.Event()

        def cancel_after_start():
            deadline = time.monotonic() + 4
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            cancel.set()

        worker = threading.Thread(target=cancel_after_start)
        worker.start()
        started = time.monotonic()
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.edit(self.turn(cancel=cancel))
        finally:
            worker.join()
        self.assertTrue(marker.exists())
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.target.read_bytes(), b"1 initial\n")
        effects = self.agent.ledger.snapshot()
        self.assertTrue(any(effect.status == "uncertain" and effect.tool_name == "verify_change" for effect in effects))

    def test_config_never_authorizes_commands_including_read_only_commands(self):
        self.configure(command="pwd", report="exit", measurements={})

        def deny_verification(request):
            self.requests.append(request)
            return AuthorizationDecision(request.tool_name == "edit_file")

        with patch("raven.agent.verification.run_shell_command") as shell:
            result = self.edit(self.turn(deny_verification), authorizer=deny_verification)
        shell.assert_not_called()
        self.assertIn("Verification: NOT_RUN", result.output)
        self.assertIn("not authorized", result.output)
        self.assertEqual(self.requests[-1].action_class.value, "process_exec")

    def test_bad_config_is_bounded_and_never_executed(self):
        self.configure(timeout_seconds="later")
        with patch("raven.agent.verification.run_shell_command") as shell:
            result = self.edit(self.turn())
        shell.assert_not_called()
        self.assertIn("Verification: ERROR", result.output)

    def test_bounded_exit_diagnostics_and_overflowing_json(self):
        self.configure(command=command("-c", "print('z'*30000); raise SystemExit(1)"),
                       report="exit", measurements={}, output_bytes=1024)
        result = self.edit(self.turn())
        self.assertIn("Verification: FAIL", result.output)
        self.assertLess(len(result.output.encode()), 900)
        truncated = ToolResult(True, "", exit_code=0, stdout='{"checks":{"x":"PASS"}}', truncated=True)
        self.assertEqual(interpret(truncated, "json", {}).status, "ERROR")
        self.assertEqual(interpret(replace(truncated, truncated=False, exit_code=1), "json", {}).status, "ERROR")

    def test_comparator_precedence_missing_evidence_and_measurement_direction(self):
        before = CheckReport("FAIL", {"a": "PASS", "b": "FAIL"}, {"higher": 1.0})
        self.assertEqual(compare(before, before, {}), "UNCHANGED")
        mixed = CheckReport("FAIL", {"a": "FAIL", "b": "PASS"}, {"higher": 2.0})
        self.assertEqual(compare(before, mixed, {"higher": Measurement("increase")}), "REGRESSED")
        self.assertEqual(compare(before, CheckReport("FAIL", {"b": "FAIL"}), {}), "UNKNOWN")
        self.assertEqual(compare(before, CheckReport("TIMEOUT"), {}), "UNKNOWN")
        higher = replace(before, measurements={"higher": 2.0})
        self.assertEqual(compare(before, higher, {"higher": Measurement("increase")}), "IMPROVED")
        self.assertEqual(compare(before, higher, {"higher": Measurement("decrease")}), "REGRESSED")
        self.assertEqual(compare(before, higher, {"higher": Measurement("decrease", 1.0)}), "UNCHANGED")

    def test_final_state_is_truthful_and_allows_one_continuation(self):
        self.configure()
        outcomes = [tool("edit_file", path="app.txt", old_text="1", new_text="2"),
                    _StreamOutcome("Everything passed.", "stop", None, None, None),
                    _StreamOutcome("The target still fails.", "stop", None, None, None)]
        displayed = []
        with patch("raven.agent.loop._stream_completion", side_effect=outcomes) as stream:
            reply = run_agent_turn(0, "mock", "Repair", agent=self.agent, on_authorize=self.approve,
                                   on_text=displayed.append)
        self.assertEqual(stream.call_count, 3)
        self.assertIn("Configured checks: FAIL", reply.verification_status)
        self.assertIn("Task incomplete", format_committed_reply(reply))
        self.assertNotIn("Everything passed.", reply.text + "".join(displayed))

    def test_passing_project_checks_cannot_verify_an_unused_csv_threshold(self):
        self.configure()
        (self.root / "items.csv").write_text("amount\n3\n6\n")
        outcomes = [tool("query_csv", path="items.csv", view="SELECT SUM(amount) FROM data"),
                    tool("edit_file", path="app.txt", old_text="1", new_text="9"),
                    _StreamOutcome("Updated to 9.", "stop")]
        with patch("raven.agent.loop._stream_completion", side_effect=outcomes):
            reply = run_agent_turn(0, "mock", "Set the value in app.txt to the sum of amounts above 5 "
                                   "in items.csv", agent=self.agent, on_authorize=self.approve)
        self.assertIn("Configured checks: PASS", reply.verification_status)
        self.assertIn("5 not used", reply.verification_status)
        self.assertEqual(reply.check_outcome, "unverified")

    def test_concurrent_change_invalidates_final_evidence(self):
        self.configure()
        turn = self.turn()
        result = self.edit(turn, new="3")
        self.assertIn("Verification: PASS", result.output)
        self.target.write_bytes(b"7 external\n")
        status, _, incomplete = turn.final_status()
        self.assertTrue(incomplete)
        self.assertIn("Configured checks: NOT_RUN", status)

    def test_latest_verification_stays_available_after_tool_compaction(self):
        recent = {"role": "assistant", "tool_calls": [{"function": {"name": "read_file"}}]}
        read = {"role": "tool", "content": "source\n" * 20}
        verified = {"role": "tool", "content": "Edit applied. Source changed: yes.\n"
                    "Verification: FAIL. Progress: UNCHANGED.\nmeasurement: 0.3 -> 0.3"}
        messages = [recent, read, recent, verified, recent, read, recent, read]
        compacted, count = compact_turn_messages(messages, keep_recent_pairs=1, max_body_chars=30)
        self.assertEqual(count, 2)
        self.assertEqual(compacted[3], verified)

    def test_ordinary_chat_never_loads_config_or_checks_source(self):
        reply = _StreamOutcome("Hello.", "stop", None, None, None)
        with patch("raven.agent.loop._stream_completion", return_value=reply), \
             patch("raven.agent.loop.VerificationTurn") as verification:
            result = run_agent_turn(0, "mock", "Say hello", agent=self.agent)
        verification.assert_not_called()
        self.assertEqual(result.verification_status, "")
        self.assertEqual(result.text, "Hello.")
