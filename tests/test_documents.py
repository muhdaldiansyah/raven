"""Round trips through the real approval gate, filesystem, and local document wheels."""
import csv
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from raven.agent import ActionClass, AuthorizationDecision, build_agent_session, conversation_agent, run_agent_turn
from raven.agent import documents
from raven.agent.verification import VerificationTurn
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.paths import _DOCUMENTS_DIR, local_path
from raven.setup.dependencies import documents_available

# Office and PDF round trips need the optional document wheels (python3 -m raven.setup.installer).
requires_documents = unittest.skipUnless(documents_available(), "optional document wheels are not installed")


def parts(data):
    with ZipFile(BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.agent = conversation_agent(self.root)
        self.ws = self.agent.workspace
        self.requests = []
        self.enterContext(patch.object(sys, "path", [str(local_path(_DOCUMENTS_DIR)), *sys.path]))

    def approve(self, request):
        self.requests.append(request)
        return AuthorizationDecision(True)

    def perform(self, tool, path, **args):
        verification = VerificationTurn(self.ws, self.agent.ledger, time.monotonic() + 10, self.approve, None)
        result, effect = self.agent.registry.dispatch(
            tool, json.dumps(dict(args, path=path)), authorizer=self.approve, workspace_root=str(self.root),
            ledger=self.agent.ledger, apply_change=verification.apply)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(effect.status, "ok")
        self.assertEqual(effect.target_path, path)
        self.assertFalse(verification.final_status()[2])
        return result.output

    def unchanged_except(self, original, path, member):
        before, after = parts(original), parts(path.read_bytes())
        self.assertNotEqual(before.pop(member), after.pop(member))
        self.assertEqual(before.keys(), after.keys())
        for name in before:
            self.assertEqual(before[name], after[name], name)

    @requires_documents
    def test_pdf_audit_hash_is_stable_across_read_sessions(self):
        from benchmarks.document_understanding.audit import inspect

        path = self.root / "report.pdf"

        def write_pdf(letter):
            data = documents.document(".pdf", None, content=(letter * 78 + "\n") * 200)
            path.write_bytes(data)
            return dict(id=path.stem, bytes=len(data), sha256=sha256(data).hexdigest(), pages=5)

        doc = write_pdf("a")
        with patch("raven.agent.pdf_read.secrets.token_bytes", side_effect=[b"a" * 16, b"b" * 16]):
            first = inspect(self.root, doc)
            second = inspect(self.root, doc)
        self.assertTrue(first["tool_output_truncated"])
        self.assertEqual(first["tool_message_sha256"], second["tool_message_sha256"])
        self.assertNotEqual(first["tool_message_sha256"], inspect(self.root, write_pdf("b"))["tool_message_sha256"])

    @requires_documents
    def test_all_seven_formats_through_approved_tools(self):
        cases = [
            ("txt", "Gate 12\r\nCafé\r\n", "12", "17"),
            ("md", "# Agenda\n\n- Budget\n- **Staffing**\n", "Budget", "Roadmap"),
            ("csv", '\ufeffProduct,Qty\r\n"Pad, A5",8\r\nPen,12\r\n', "Pen,12", "Pen,17"),
            ("docx", "Dispatch\n\nOwner: Aisha", "Aisha", "Malik"),
            ("pptx", "Launch\nMay\n\nOwner\nAisha", "May", "June"),
            ("xlsx", 'Item,Quantity\n"Pad, A5",8\nPen,12', "Sheet1!B2=8", "17"),
            ("pdf", "Project Orion", "", "Review complete"),
        ]
        for suffix, content, old, new in cases:
            with self.subTest(format=suffix):
                name = "brief." + suffix
                path = self.root / name
                self.requests.clear()
                self.perform("write_file", name, content=content)
                created = path.read_bytes()
                self.ws.forget_reads()
                self.assertFalse(self.ws.edit_file(name, old, new).ok)
                self.assertIn(old or content, self.perform("read_file", name))
                self.perform("edit_file", name, old_text=old, new_text=new)
                edited = path.read_bytes()
                self.assertNotEqual(created, edited)
                self.assertIn(new, self.perform("read_file", name))
                if suffix in ("txt", "md", "csv"):
                    self.assertEqual(created, content.encode())
                    self.assertEqual(edited, content.replace(old, new).encode())
                    if suffix == "csv":
                        with path.open(encoding="utf-8-sig", newline="") as handle:
                            self.assertEqual(list(csv.reader(handle)), [["Product", "Qty"], ["Pad, A5", "8"], ["Pen", "17"]])
                elif suffix == "docx":
                    from docx import Document
                    for data, owner in [(created, "Aisha"), (edited, "Malik")]:
                        doc = Document(BytesIO(data))
                        self.assertEqual([p.text for p in doc.paragraphs], ["Dispatch", "Owner: " + owner])
                elif suffix == "pptx":
                    from pptx import Presentation
                    for data, month in [(created, "May"), (edited, "June")]:
                        deck = Presentation(BytesIO(data))
                        self.assertEqual([[s.text for s in slide.shapes] for slide in deck.slides],
                                         [["Launch", month], ["Owner", "Aisha"]])
                elif suffix == "xlsx":
                    for data, quantity in [(created, "8"), (edited, "17")]:
                        package = parts(data)
                        sheet = ET.fromstring(package["xl/worksheets/sheet1.xml"])
                        self.assertEqual(sheet.find(".//{*}c[@r='B2']/{*}v").text, quantity)
                        self.assertEqual(sheet.find(".//{*}c[@r='B3']/{*}v").text, "12")
                        self.assertIn(b"Pad, A5", package["xl/sharedStrings.xml"])
                else:
                    from pypdf import PdfReader
                    self.assertTrue(edited.startswith(created))
                    self.assertIn("Append PDF pages", self.requests[2].summary)
                    self.assertEqual([page.extract_text().strip() for page in PdfReader(path).pages], [content, new])
                self.perform("delete_file", name)
                self.assertFalse(path.exists())
                self.assertNotIn(path, self.ws._fingerprints)
                self.assertEqual([req.tool_name for req in self.requests],
                                 ["write_file", "read_file", "edit_file", "read_file", "delete_file"])
                self.assertEqual(self.requests[-1].action_class, ActionClass.DESTRUCTIVE)
                self.assertIn("Permanently delete", self.requests[-1].summary)
                self.assertIn(str(self.root), self.requests[-1].summary)

    @requires_documents
    def test_word_table_mixed_styles_header_and_unrelated_parts(self):
        from docx import Document
        doc = Document()
        path = self.root / "minutes.DOCX"
        doc.sections[0].header.paragraphs[0].text = "Confidential"
        paragraph = doc.add_paragraph()
        paragraph.add_run("Owner: ").bold = True
        paragraph.add_run("Zoë").italic = True
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "Next meeting"
        doc.save(path)
        original = path.read_bytes()
        self.assertIn("Next meeting", self.perform("read_file", path.name))
        self.assertFalse(self.ws.edit_file(path.name, "Owner: Zoë", "Malik").ok)
        self.assertEqual(path.read_bytes(), original)
        self.perform("edit_file", path.name, old_text="Zoë", new_text="李 & Sam")
        self.unchanged_except(original, path, "word/document.xml")
        again = Document(path)
        self.assertEqual(again.paragraphs[0].text, "Owner: 李 & Sam")
        self.assertTrue(again.paragraphs[0].runs[0].bold)
        self.assertTrue(again.paragraphs[0].runs[1].italic)
        self.assertEqual(again.tables[0].cell(0, 0).text, "Next meeting")
        self.assertEqual(again.sections[0].header.paragraphs[0].text, "Confidential")

    @requires_documents
    def test_slide_order_notes_and_text_format(self):
        from pptx import Presentation
        path = self.root / "review.pptx"
        self.perform("write_file", path.name, content="Agenda\nReview\n---\nResults\nPending")
        deck = Presentation(path)
        slide = deck.slides[1]
        slide.notes_slide.notes_text_frame.text = "Speaker notes"
        slide.shapes[1].text_frame.paragraphs[0].runs[0].font.bold = True
        ids = deck.slides._sldIdLst
        ids.insert(0, ids[-1])
        deck.save(path)
        original = path.read_bytes()
        read = self.perform("read_file", path.name)
        self.assertLess(read.index("Results"), read.index("Agenda"))
        self.perform("edit_file", path.name, old_text="Pending", new_text="Complete")
        self.unchanged_except(original, path, "ppt/slides/slide2.xml")
        slide = Presentation(path).slides[0]
        self.assertTrue(slide.shapes[1].text_frame.paragraphs[0].runs[0].font.bold)
        self.assertEqual(slide.shapes[1].text, "Complete")
        self.assertEqual(slide.notes_slide.notes_text_frame.text, "Speaker notes")

    @requires_documents
    def test_shared_strings_numeric_styles_formula_and_other_sheet(self):
        from xlsxwriter import Workbook
        path = self.root / "sales.xlsx"
        with Workbook(path) as book:
            sheet = book.add_worksheet("South")
            sheet.write("A1", "Tea")
            sheet.write("A2", "Tea")
            sheet.write("B1", 20, book.add_format({"num_format": "#,##0.00"}))
            sheet.write_formula("C1", "=B1*2")
            book.add_worksheet("North").write("B1", 20)
        original = path.read_bytes()
        read = self.perform("read_file", path.name)
        self.assertIn("South!C1==B1*2", read)
        for old, new in [("Tea", "Coffee"), ("20", "21"), ("South!A2=Tea", "Tea"),
                         ("South!B1=20", "foo"), ("South!C1==B1*2", "99")]:
            self.assertFalse(self.ws.edit_file(path.name, old, new).ok)
            self.assertEqual(path.read_bytes(), original)
        self.perform("edit_file", path.name, old_text="South!A2=Tea", new_text="Coffee")
        self.perform("edit_file", path.name, old_text="South!B1=20", new_text="South!B1=21")
        self.unchanged_except(original, path, "xl/worksheets/sheet1.xml")
        sheet = ET.fromstring(parts(path.read_bytes())["xl/worksheets/sheet1.xml"])
        cells = {c.get("r"): c for c in sheet.iterfind(".//{*}c")}
        self.assertEqual(cells["A1"].get("t"), "s")
        self.assertEqual(cells["A2"].findtext("{*}is/{*}t"), "Coffee")
        self.assertEqual((cells["B1"].get("s"), cells["B1"].findtext("{*}v")), ("1", "21"))
        self.assertEqual(cells["C1"].findtext("{*}f"), "B1*2")

    @requires_documents
    def test_protected_sheet_and_signed_package_stay_intact(self):
        from xlsxwriter import Workbook
        path = self.root / "locked.xlsx"
        with Workbook(path) as book:
            sheet = book.add_worksheet()
            sheet.write("A1", "Locked")
            sheet.protect()
        for reason in ("protected", "signed"):
            if reason == "signed":
                with ZipFile(path, "a") as package:
                    package.writestr("_xmlsignatures/sig1.xml", "<Signature/>")
            before = path.read_bytes()
            self.assertIn("Locked", self.perform("read_file", path.name))
            failure = self.ws.edit_file(path.name, "Locked", "Changed")
            self.assertFalse(failure.ok)
            self.assertIn(reason, failure.error)
            self.assertEqual(path.read_bytes(), before)

    @requires_documents
    def test_xlsx_treats_data_as_values(self):
        path = self.root / "codes.xlsx"
        self.perform("write_file", path.name, content="001,=1+2,https://example.com,12.75")
        package = parts(path.read_bytes())
        sheet = ET.fromstring(package["xl/worksheets/sheet1.xml"])
        self.assertEqual([c.get("t", "n") for c in sheet.iterfind(".//{*}c")], ["s", "s", "s", "n"])
        self.assertIsNone(sheet.find(".//{*}f"))
        self.assertIsNone(sheet.find(".//{*}hyperlink"))
        self.assertIn(b"001", package["xl/sharedStrings.xml"])

    @requires_documents
    def test_pdf_multiple_appends_and_unsupported_changes(self):
        from pypdf import PdfReader, PdfWriter
        path = self.root / "receipt.pdf"
        self.perform("write_file", path.name, content="Café €4.50 (paid)")
        self.assertEqual(self.perform("read_file", path.name).splitlines()[1:], ["1: Café €4.50 (paid)"])
        for line in ["Summary", "Approved"]:
            before = path.read_bytes()
            self.perform("edit_file", path.name, old_text="", new_text=line)
            self.assertTrue(path.read_bytes().startswith(before))
        first = self.ws.read_file(path.name, end_line=1)
        self.assertIn("[Physical PDF page 1 of 3]", first.output)
        self.assertIsNone(first.next_cursor)
        tail = self.ws.read_file(path.name, start_line=2)
        self.assertEqual(tail.pdf_pages, ((1, 2), (2, 3), (3, 5)))
        self.assertIn("5: Approved", tail.output)
        reader = PdfReader(path, strict=True)
        self.assertEqual([p.extract_text().strip() for p in reader.pages], ["Café €4.50 (paid)", "Summary", "Approved"])
        before = path.read_bytes()
        self.assertFalse(self.ws.edit_file(path.name, "paid", "refunded").ok)
        self.assertFalse(self.ws.edit_file(path.name, "", "北京").ok)
        self.assertEqual(path.read_bytes(), before)
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=400)
        writer.write(path)
        self.assertIn("No extractable text", self.perform("read_file", path.name))
        writer.encrypt("secret")
        writer.write(path)
        self.assertFalse(self.ws.read_file(path.name).ok)

    def test_fail_closed_on_invalid_input_missing_wheels_or_failed_reopen(self):
        for ext in documents.FORMATS:
            path = self.root / ("broken" + ext)
            path.write_bytes(b"Plain text masquerading as a document")
            self.assertFalse(self.ws.read_file(path.name).ok)
            self.assertFalse(self.ws.write_file(path.name, "discard", overwrite=True).ok)
            self.assertFalse(self.ws.edit_file(path.name, "Plain", "Other").ok)
            self.assertEqual(path.read_bytes(), b"Plain text masquerading as a document")
        with patch.object(documents, "local_path", return_value=self.root / "absent"):
            self.assertFalse(self.ws.write_file("a.docx", "Hello").ok)
            self.assertTrue(self.ws.write_file("a.md", "Hello").ok)
        with patch.object(documents, "_create_office", return_value=(b"invalid package", ["Hello"])):
            self.assertFalse(self.ws.write_file("a.docx", "Hello").ok)
        self.assertFalse((self.root / "a.docx").exists())
        self.assertFalse(self.ws.write_file("a.xlsx", '"unfinished').ok)
        with ZipFile(self.root / "unsafe.docx", "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "abc">]><x>&a;</x>')
        self.assertFalse(self.ws.read_file("unsafe.docx").ok)

    @requires_documents
    def test_large_document_freshness_rechecked_before_publish(self):
        path = self.root / "archive.docx"
        self.perform("write_file", path.name, content="Draft")
        with ZipFile(path, "a") as package:
            package.writestr("word/media/other.bin", os.urandom(300_000))
        self.perform("read_file", path.name)
        self.perform("edit_file", path.name, old_text="Draft", new_text="Final")

        def raced(change, publish):
            path.write_bytes(b"Updated elsewhere")
            return publish()

        result = self.ws.edit_file(path.name, "Final", "Published", apply=raced)
        self.assertEqual(result.code, "STALE_FILE")
        self.assertEqual(self.ws.delete_file(path.name).code, "STALE_FILE")
        self.assertEqual(path.read_bytes(), b"Updated elsewhere")
        self.assertFalse(list(self.root.glob(".raven-tmp-*")))
        path.write_bytes(b"a" * (documents.MAX_BYTES + 1))
        self.assertFalse(self.ws.read_file(path.name).ok)

    def test_delete_confined_to_single_regular_file_and_fresh_snapshot(self):
        safe = self.root / "safe.txt"
        safe.write_text("Keep")
        (self.root / ".env").write_text("Keep")
        (self.root / ".git").mkdir()
        (self.root / ".git/config").write_text("Keep")
        (self.root / "link").symlink_to(safe)
        (self.root / "folder").symlink_to(self.root, target_is_directory=True)
        for name in (".", "..", "../safe.txt", ".env", ".git/config", "missing", "link", "folder/safe.txt"):
            self.assertFalse(self.ws.delete_file(name).ok, name)
        self.assertTrue((self.root / "link").is_symlink())
        self.assertTrue((self.root / ".env").exists())
        self.assertTrue((self.root / ".git/config").exists())
        self.assertEqual(safe.read_text(), "Keep")
        self.ws.read_file(safe.name)
        safe.write_text("New version")
        self.assertEqual(self.ws.delete_file(safe.name).code, "STALE_FILE")
        self.assertEqual(safe.read_text(), "New version")

    def test_no_authority_before_approval_and_denied_deletion_ends_turn(self):
        for agent in (self.agent, build_agent_session(self.root)):
            with patch.object(agent.workspace, "resolve_path", side_effect=AssertionError) as resolve:
                for name, args in (("delete_file", {}), ("write_file", {"content": "Hello"}),
                                   ("edit_file", {"old_text": "", "new_text": "Page"})):
                    result, effect = agent.registry.dispatch(name, json.dumps(dict(args, path="memo.pdf")))
                    self.assertEqual(effect.status, "denied")
                resolve.assert_not_called()
            call = ToolCall("id", "delete_file", json.dumps({"path": "memo.pdf"}))
            with patch("raven.agent.loop._stream_completion", return_value=_StreamOutcome(
                    "", "tool_calls", tool_calls=(call,))) as generate:
                reply = run_agent_turn(1, "local", "Delete memo.pdf", agent=agent)
            generate.assert_called_once()
            self.assertEqual(reply.effects[0].status, "denied")

    def test_delete_rechecks_identity_after_resolution(self):
        target = self.root / "old.txt"
        target.write_text("First")
        replacement = self.root / "replacement.txt"
        replacement.write_text("Second")
        resolve = self.ws.resolve_path

        def swap(*args, **kwargs):
            path = resolve(*args, **kwargs)
            if lookup.call_count == 2:
                replacement.replace(path)
            return path

        with patch.object(self.ws, "resolve_path", side_effect=swap) as lookup:
            self.assertEqual(self.ws.delete_file(target.name).code, "STALE_FILE")
        self.assertEqual(target.read_text(), "Second")

    def test_cancelled_approval_and_hidden_path(self):
        target = self.root / "memo.pdf"
        target.write_bytes(b"Untouched")
        event = threading.Event()

        def cancel(request):
            event.set()
            return AuthorizationDecision(True)

        with self.assertRaises(KeyboardInterrupt):
            self.agent.registry.dispatch("delete_file", '{"path":"memo.pdf"}', authorizer=cancel, cancel_event=event)
        self.assertEqual(target.read_bytes(), b"Untouched")
        deny = Mock(return_value=AuthorizationDecision(False))
        self.agent.registry.dispatch("delete_file", json.dumps({"path": "a\n\u202efile"}), authorizer=deny)
        request = deny.call_args.args[0]
        self.assertNotIn("\n", request.summary)
        self.assertIn(repr("a\n\u202efile"), request.summary)

    def test_single_approved_delete_needs_no_read_and_clears_previous_verification(self):
        target = self.root / "draft.txt"
        target.write_text("Private draft")
        with patch.object(self.ws, "_read_bytes_safe", side_effect=AssertionError("unexpected read")):
            self.perform("delete_file", target.name)
        self.assertFalse(target.exists())
        create = ToolCall("a", "write_file", '{"path":"draft.txt","content":"New draft"}')
        delete = ToolCall("b", "delete_file", '{"path":"draft.txt"}')
        with patch("raven.agent.loop._stream_completion", side_effect=[
                _StreamOutcome("", "tool_calls", tool_calls=(create,)),
                _StreamOutcome("", "tool_calls", tool_calls=(delete,)), _StreamOutcome("Deleted.", "stop")]):
            reply = run_agent_turn(1, "local", "Create then delete draft.txt", agent=self.agent,
                                   on_authorize=self.approve)
        self.assertFalse(target.exists())
        self.assertEqual(reply.verification_status, "")
        self.assertEqual([(e.tool_name, e.status) for e in reply.effects], [("write_file", "ok"), ("delete_file", "ok")])
