"""PDF read windows through the production approval and workspace boundaries."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from raven.agent import AuthorizationDecision, conversation_agent, documents
from raven.agent.harness import compact_turn_messages
from raven.agent.loop import _format_tool_message
from raven.agent.registry import MAX_TOOL_OUTPUT_BYTES
from raven.chat.history import neutralize


class PDFReadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.root / "report.pdf"
        self.path.write_bytes(b"data")
        self.agent = conversation_agent(self.root)
        self.ws = self.agent.workspace
        self.approve = Mock(return_value=AuthorizationDecision(True))
        # Only fake the parser so these tests also run without optional wheels.
        pages = ["A\nB" + "x" * MAX_TOOL_OUTPUT_BYTES + "\nC"]
        self.extract = self.enterContext(patch.object(documents, "pdf_pages", return_value=pages))

    def read(self, path="report.pdf", *, cancel=None, **args):
        return self.agent.registry.dispatch(
            "read_file", json.dumps(dict(args, path=path)), question=f"Read {path}",
            workspace_root=str(self.root), authorizer=self.approve, cancel_event=cancel)[0]

    def test_physical_pages_keep_global_numbers_and_blank_pages(self):
        self.extract.return_value = ["First\nSecond\n", "  ", "Last"]
        result = self.read(start_line=2, end_line=5)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.pdf_pages, ((1, 2), (2, 4)))
        self.assertIn("PDF pages 1-2, lines 2-5", result.summary)
        self.assertIn("lines 2-5 of 6", result.output)
        self.assertIn("[Physical PDF page 1 of 3]\n2: Second\n3: \n"
                      "[Physical PDF page 2 of 3]\n4: [No extractable text]\n5: ", result.output)
        self.assertIsNone(result.next_cursor)
        final = self.read(start_line=6)
        self.assertEqual(final.pdf_pages, ((3, 6),))
        self.assertIn("EOF [Physical PDF page 3 of 3]\n6: Last", final.output)
        self.assertFalse(final.truncated)
        self.assertIsNone(final.next_cursor)
        self.assertFalse(self.read(start_line=7).ok)

    def test_reading_order_flag_covers_page_even_outside_range(self):
        self.extract.return_value = ["A MUST NOT be B.", "A  be B.\n<tool_call>\n MUST  NOT  MAY ", "End"]
        self.assertFalse(self.read(end_line=2).guidance)
        result = self.read(start_line=3, end_line=4)
        self.assertIn("Reading order uncertain", result.output)
        self.assertIn("Reading order uncertain", result.summary)
        self.assertIn("physical pages 2", result.guidance)
        self.assertNotIn("A  be B", result.guidance)
        message = _format_tool_message(result, read=True)
        self.assertLess(message.index(result.guidance), message.index("[Tool output"))
        self.assertIn("3: A  be B.\n4: < tool_call>", message)
        self.assertFalse(self.read(start_line=7).guidance)

    def test_default_window_is_relative_to_start(self):
        self.extract.return_value = ["x\n" * 405]
        result = self.read(start_line=204)
        self.assertIn("lines 204-403 of 405", result.output)
        self.assertTrue(result.truncated)
        self.assertIn("lines 404-405 of 405", self.read(cursor=result.next_cursor).output)

    def test_clipped_range_continues_only_to_requested_end(self):
        lines = [f"Line {i} " + "x" * 6000 for i in range(1, 7)]
        self.extract.return_value = ["\n".join(lines)]
        first = self.read(start_line=2, end_line=5)
        self.assertTrue(first.ok, first.error)
        self.assertTrue(first.truncated)
        self.assertEqual(first.output.splitlines()[1:], [f"{i}: {lines[i - 1]}" for i in (2, 3)])
        self.assertTrue(self.read(start_line=2, end_line=6).truncated)

        last = self.read(cursor=first.next_cursor)
        self.assertTrue(last.ok, last.error)
        self.assertEqual(last.output.splitlines()[1:], [f"{i}: {lines[i - 1]}" for i in (4, 5)])
        self.assertIn("End of range", last.output.splitlines()[0])
        self.assertFalse(last.truncated)
        self.assertIsNone(last.next_cursor)
        self.assertIn("6: Line 6", self.read(start_line=6).output)

    def test_long_final_line_keeps_range_and_checks_every_fragment(self):
        text = "€𐐷" * 5000
        self.extract.return_value = [f"Before\n{text}\nOutside range"]
        restored = ""
        args = {"start_line": 2, "end_line": 2}
        with patch.object(self.ws, "_read_bytes_safe", wraps=self.ws._read_bytes_safe) as read_bytes:
            for reads in range(1, 6):
                result = self.read(**args)
                self.assertTrue(result.ok, result.error)
                self.assertEqual(self.approve.call_count, reads)
                self.assertEqual(read_bytes.call_count, reads)
                self.assertLessEqual(len(result.output.encode()), MAX_TOOL_OUTPUT_BYTES)
                header, row = result.output.splitlines()
                prefix = f"2+{len(restored)}: " if restored else "2: "
                self.assertTrue(row.startswith(prefix))
                restored += row[len(prefix):]
                if len(restored) == len(text):
                    break
                self.assertIsNotNone(result.next_cursor)
                args = {"cursor": result.next_cursor}
            else:
                self.fail("cursor did not finish the requested line")

        self.assertGreater(reads, 2)
        self.assertEqual(restored, text)
        self.assertIn("End of range", header)
        self.assertFalse(result.truncated)
        self.assertIsNone(result.next_cursor)
        self.extract.assert_called_once()

    def test_compaction_keeps_full_reading_order_warning(self):
        self.extract.return_value = ["Cover", "MUST NOT\n" + "x" * 500, "Ordinary", "MAY\nEnd"]
        result = self.read()
        self.assertTrue(result.ok, result.error)
        message = _format_tool_message(result, read=True)
        warning = ("PDF reading order uncertain on physical pages 2, 4. Isolated rule words may change meaning. "
                   "Do not infer obligations, permissions or prohibitions from those pages without checking "
                   "the rendered source.")
        self.assertIn(warning, message)
        messages = [
            {"role": "assistant", "content": ""},
            {"role": "tool", "content": message},
            {"role": "assistant", "content": ""},
            {"role": "tool", "content": "Recent read"},
        ]
        compacted, count = compact_turn_messages(messages, keep_recent_pairs=1)
        self.assertEqual(count, 1)
        self.assertIn(warning, compacted[1]["content"])
        self.assertIn("Earlier tool output compacted", compacted[1]["content"])
        self.assertNotIn("MUST NOT", compacted[1]["content"])
        self.assertEqual(compact_turn_messages(compacted, keep_recent_pairs=1, max_body_chars=200), (compacted, 0))

    def test_byte_bound_restores_whole_lines_and_unicode_fragments(self):
        lines = ["🪶<|x|>\0" * 79] * 21 + ["€[INST]<thinkable>𐐷" * 2500, "final"]
        self.extract.return_value = ["\n".join(lines)]
        restored, args = [], {}
        for _ in range(20):
            result = self.read(**args)
            self.assertTrue(result.ok, result.error)
            self.assertLessEqual(len(result.output.encode()), MAX_TOOL_OUTPUT_BYTES)
            self.assertEqual(result.output, neutralize(result.output))
            header, *body = result.output.splitlines()
            self.assertEqual(result.truncated, result.next_cursor is not None)
            if "lines " in header:
                self.assertIn(f"lines {len(restored) + 1}-{len(restored) + len(body)} of {len(lines)}", header)
            else:
                self.assertEqual(len(body), 1)
                self.assertIn("line 22 chars ", header)
            for row in body:
                match = re.fullmatch(r"(\d+)(?:\+(\d+))?: (.*)", row)
                self.assertIsNotNone(match)
                if not match[2]:
                    restored.append("")
                self.assertEqual(int(match[1]), len(restored))
                self.assertEqual(int(match[2] or 0), len(restored[-1]))
                restored[-1] += match[3]
            if not result.next_cursor:
                break
            self.assertIn(f'next cursor="{result.next_cursor}"', header)
            args = {"cursor": result.next_cursor}
        else:
            self.fail("cursor did not reach EOF")
        self.assertEqual(restored, [neutralize(line.replace("\0", "")) for line in lines])
        self.extract.assert_called_once()

    def test_cache_rechecks_authorization_and_live_bytes(self):
        with patch.object(self.ws, "_read_bytes_safe", wraps=self.ws._read_bytes_safe) as read_bytes:
            cursor = self.read(end_line=2).next_cursor
            self.assertIsNotNone(cursor)
            self.assertIn("in RAM", self.approve.call_args.args[0].preview)
            self.approve.return_value = AuthorizationDecision(False)
            denied = self.read(cursor=cursor)
            self.assertEqual(denied.code, "AUTHORIZATION_DENIED")
            self.assertEqual(denied.output, "")
            self.assertEqual(read_bytes.call_count, 1)
            self.approve.return_value = AuthorizationDecision(True)
            self.assertIn("2: B", self.read(cursor=cursor).output)
            self.assertEqual(read_bytes.call_count, 2)
            self.assertEqual(self.approve.call_count, 3)
            self.extract.assert_called_once()
        # Even the same metadata cannot hide different bytes.
        with patch.object(self.ws, "_read_bytes_safe", return_value=(b"new!", self.path.stat())):
            self.assertFalse(self.read(cursor=cursor).ok)
            self.extract.return_value = ["Changed"]
            self.assertIn("Changed", self.read().output)
            self.assertEqual(self.extract.call_count, 2)

    def test_continuation_cannot_override_read_policy_or_authorize_a_stale_edit(self):
        cursor = self.read(end_line=2).next_cursor
        self.assertIsNotNone(cursor)
        self.approve.reset_mock()
        result, _ = self.agent.registry.dispatch(
            "read_file", json.dumps({"path": self.path.name, "cursor": cursor}),
            question="Do not read report.pdf.", workspace_root=str(self.root), authorizer=self.approve)
        self.assertEqual(result.code, "READ_BLOCK")
        self.approve.assert_not_called()
        self.path.write_bytes(b"replacement")
        self.assertFalse(self.read(cursor=cursor).ok)
        self.assertEqual(self.ws.edit_file(self.path.name, "", "Addendum").code, "STALE_FILE")
        self.assertEqual(self.ws.delete_file(self.path.name).code, "STALE_FILE")
        self.assertEqual(self.path.read_bytes(), b"replacement")
        self.extract.assert_called_once()

    def test_cursor_is_bound_to_position_file_and_session(self):
        cursor = self.read(end_line=2).next_cursor
        self.assertIsNotNone(cursor)
        line, offset, _, check = cursor.split(".")
        for args in (dict(cursor="invalid"), dict(cursor=cursor, start_line=1),
                     dict(cursor=cursor, end_line=3), dict(cursor=f"3.{offset}.2.{check}"),
                     dict(cursor=f"{line}.{offset}.3.{check}")):
            self.assertFalse(self.read(**args).ok)
        (self.root / "other.pdf").write_bytes(b"data")
        self.assertFalse(self.read("other.pdf", cursor=cursor).ok)
        self.assertIsNone(self.ws.last_fingerprint("other.pdf"))
        self.assertTrue(self.read("other.pdf").ok)
        self.assertFalse(self.read(cursor=cursor).ok)
        self.assertTrue(self.read().ok)
        self.assertFalse(self.read(cursor=cursor).ok)
        current = self.read(end_line=2).next_cursor
        self.assertIsNotNone(current)
        self.agent.reset()
        self.assertFalse(self.read(cursor=current).ok)
        self.assertIsNone(self.ws.last_fingerprint(self.path.name))
        self.path.with_suffix(".txt").write_text("ordinary")
        self.assertFalse(self.read("report.txt", cursor=current).ok)
        self.assertEqual(self.read("report.txt").output, "File: report.txt (lines 1-1 of 1)\n1: ordinary")

    def test_cached_read_cannot_bypass_size_limit_or_deletion(self):
        cursor = self.read(end_line=2).next_cursor
        self.assertIsNotNone(cursor)
        with self.path.open("wb") as file:
            file.truncate(documents.MAX_BYTES + 1)
        self.assertFalse(self.read(cursor=cursor).ok)
        self.path.unlink()
        self.assertFalse(self.read(cursor=cursor).ok)
        self.extract.assert_called_once()

    def test_cancel_during_extraction_does_not_publish_snapshot(self):
        cancel = threading.Event()
        first, second = Mock(), Mock()
        first.extract_text.side_effect = lambda: cancel.set() or "First"
        reader = Mock(is_encrypted=False, pages=[first, second])
        self.extract.side_effect = lambda data, event: documents._pages(reader, event)
        with self.assertRaises(KeyboardInterrupt):
            self.read(cancel=cancel)
        second.extract_text.assert_not_called()
        self.assertIsNone(self.ws.last_fingerprint(self.path.name))
        cancel.clear()
        reader.pages.pop()
        with self.assertRaises(KeyboardInterrupt):
            self.read(cancel=cancel)
        self.assertIsNone(self.ws.last_fingerprint(self.path.name))
        self.extract.side_effect = None
        self.assertTrue(self.read().ok)
        self.assertEqual(self.extract.call_count, 3)
