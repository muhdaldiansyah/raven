"""Convert approved, bounded file snapshots in memory. No document code receives a user path."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import csv
from decimal import Decimal
from io import BytesIO, StringIO
import posixpath
import re
import sys
import textwrap
import threading
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from raven.paths import _DOCUMENTS_DIR, _install_hint, local_path

FORMATS = {".pdf", ".docx", ".pptx", ".xlsx"}
MAX_BYTES = 4 * 1024 * 1024
MAX_TEXT = 1024 * 1024
MAX_PAGES = 100


class DocumentError(ValueError):
    pass


@contextmanager
def _support(suffix: str) -> Iterator[None]:
    """Use the pinned libraries and the same parser limits on every read and write."""
    target = local_path(_DOCUMENTS_DIR)
    try:
        if not target.is_dir():
            raise ImportError
        if str(target) not in sys.path:
            sys.path.insert(0, str(target))
        if suffix == ".pdf":
            from pypdf import apply_configuration
            with apply_configuration(jbig2dec_binary=None, page_tree_maximum_entries=MAX_PAGES,
                                     stream_decoding_work_maximum_length=24 * 1024 * 1024):
                yield
        else:
            yield
    except ImportError as exc:
        raise DocumentError(f"Document support unavailable. Run `{_install_hint()}` in Raven's folder.") from exc
    except DocumentError:
        raise
    except Exception as exc:
        # Third-party parsers raise many different exceptions for malformed files.
        raise DocumentError(f"Invalid or unsupported {suffix} document: {exc}") from exc


def document(suffix: str, data: bytes | None, *, content: str | None = None,
             old_text: str | None = None) -> str | bytes:
    """Read when content is absent, create when data is absent, otherwise edit."""
    with _support(suffix):
        if content is not None and len(content.encode()) > 256 * 1024:
            raise DocumentError("Document input exceeds 256 KiB.")
        if suffix == ".pdf":
            if old_text:
                raise DocumentError("PDF supports appending new pages only (old_text must be empty).")
            result = _pdf(data, content)
        else:
            result = _office(suffix, data, content, old_text)
        if isinstance(result, bytes) and len(result) > MAX_BYTES:
            raise DocumentError("Result exceeds the 4 MiB document limit.")
        return result


def pdf_pages(data: bytes, cancel_event: threading.Event | None = None) -> list[str]:
    """Extract physical pages from an authorized snapshot, without adding labels."""
    if len(data) > MAX_BYTES:
        raise DocumentError("PDF exceeds the 4 MiB document limit.")
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    with _support(".pdf"):
        from pypdf import PdfReader
        return _pages(PdfReader(BytesIO(data), strict=True), cancel_event)


def _pages(reader, cancel_event: threading.Event | None = None) -> list[str]:
    if reader.is_encrypted:
        raise DocumentError("Encrypted PDFs are unsupported.")
    if not 1 <= len(reader.pages) <= MAX_PAGES:
        raise DocumentError(f"Expected a PDF with 1–{MAX_PAGES} pages.")
    pages = []
    size = 0
    for page in reader.pages:
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt
        text = page.extract_text()
        size += len(text)
        if size > MAX_TEXT:
            raise DocumentError("Too much PDF text.")
        pages.append(text)
    return pages


def _pdf(data: bytes | None, content: str | None) -> str | bytes:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as Name

    reader = PdfReader(BytesIO(data), strict=True) if data is not None else None
    original = _pages(reader) if reader else []
    if content is None:
        # Synthetic page labels get copied into subsequent append proposals.
        return "\n\n".join(text.rstrip() or "[No extractable text]" for text in original)
    if not content.strip():
        raise DocumentError("Provide text for the new PDF pages.")
    if reader and ("/AcroForm" in reader.root_object or "/Perms" in reader.root_object):
        raise DocumentError("Cannot append to forms or signed PDFs.")

    writer = PdfWriter(reader, incremental=True) if reader else PdfWriter()
    if reader and (0, len(writer._objects) + 1) in reader.resolved_objects:
        # pypdf 7.4 omits its own cross-reference stream from the object list.
        # Reserve that ID or the next append can disappear when reopened.
        writer._objects.append(None)
    if not reader:
        writer.pdf_header = "%PDF-1.5"

    # Fixed-width Type 1 text. Hex operands keep input separate from PDF operators.
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Courier"), Name("/Encoding"): Name("/WinAnsiEncoding")})
    lines = [line for para in content.splitlines() for line in (textwrap.wrap(para, 78) or [""])]
    expected = []
    for start in range(0, len(lines), 48):
        if len(original) + len(expected) >= MAX_PAGES:
            raise DocumentError(f"PDF would exceed {MAX_PAGES} pages.")
        block = lines[start:start + 48]
        expected.append("".join("".join(block).split()))
        page = writer.add_blank_page(width=612, height=792)
        page["/Resources"][Name("/Font")] = DictionaryObject({Name("/F1"): font})
        stream = DecodedStreamObject()
        try:
            body = "".join(f"<{line.encode('cp1252').hex()}> Tj T*\n" for line in block)
        except UnicodeEncodeError as exc:
            raise DocumentError("New PDF text must fit Windows-1252 (Western European).") from exc
        stream.set_data(f"BT /F1 11 Tf 48 735 Td 14 TL\n{body}ET\n".encode())
        page.replace_contents(stream)

    output = BytesIO()
    writer.write(output)
    candidate = output.getvalue()
    pages = _pages(PdfReader(BytesIO(candidate), strict=True))
    if (data is not None and not candidate.startswith(data) or pages[:len(original)] != original
            or ["".join(page.split()) for page in pages[len(original):]] != expected):
        raise DocumentError("PDF content changed unexpectedly on reopening.")
    return candidate


# Office Open XML. Use the authoring libraries for fresh packages only. Editing
# a single part avoids re-exporting unrelated formatting, drawings and formulas.
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _number(value: str) -> bool:
    return (len(value.lstrip("-").replace(".", "")) <= 15
            and re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value) is not None)


def _create_office(suffix, content):
    output = BytesIO()
    expected = []
    if suffix == ".docx":
        from docx import Document
        doc = Document()
        expected = [line for line in content.splitlines() if line.strip()]
        if len(expected) > 5000:
            raise DocumentError("Too many Word paragraphs.")
        for line in expected:
            doc.add_paragraph(line)
        doc.save(output)
    elif suffix == ".pptx":
        from pptx import Presentation
        deck = Presentation()
        blocks = re.split(r"\n(?:[ \t]*(?:---[ \t]*)?\n)+", content.replace("\r\n", "\n").strip())
        for index, block in enumerate(blocks, 1):
            lines = block.strip().splitlines()
            if not lines or index > MAX_PAGES or len(lines) > 50:
                raise DocumentError("Use 1–100 slides, at most 50 lines each, separated by blank lines or ---.")
            slide = deck.slides.add_slide(deck.slide_layouts[1])
            slide.shapes.title.text = lines[0]
            slide.placeholders[1].text = "\n".join(lines[1:])
            expected.extend([f"Slide {index}", lines[0], *(lines[1:] or [""])])
        deck.save(output)
    else:
        from xlsxwriter import Workbook
        from xlsxwriter.utility import xl_rowcol_to_cell
        with Workbook(output, {"in_memory": True}) as book:
            sheet = book.add_worksheet()
            for row, fields in enumerate(csv.reader(StringIO(content, newline=""), strict=True)):
                for col, value in enumerate(fields):
                    if not value:
                        continue
                    if _number(value):
                        status = sheet.write_number(row, col, Decimal(value))
                        value = format(Decimal(value), ".16G")
                    else:
                        status = sheet.write_string(row, col, value)
                    if status or len(expected) >= 50_000:
                        raise DocumentError("Excel cell or worksheet exceeds the supported limits.")
                    expected.append(f"Sheet1!{xl_rowcol_to_cell(row, col)}={value}")
    return output.getvalue(), expected


def _xml(package, name):
    from lxml import etree
    root = etree.fromstring(package.read(name), etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        raise DocumentError("Office XML with a document type is unsupported.")
    return root


def _parts(package, suffix, editing):
    if suffix == ".docx":
        if editing and "word/settings.xml" in package.namelist():
            settings = _xml(package, "word/settings.xml")
            if settings.find(_WORD + "documentProtection") is not None:
                raise DocumentError("Cannot edit a protected Word document.")
        yield "", "word/document.xml"
        return
    if suffix == ".pptx":
        folder, main, selector = "ppt", "presentation.xml", "{*}sldIdLst/{*}sldId"
    else:
        folder, main, selector = "xl", "workbook.xml", "{*}sheets/{*}sheet"
    # Relationship IDs determine display order, which can differ from part numbers.
    rels = {rel.get("Id"): rel.get("Target") for rel in _xml(package, f"{folder}/_rels/{main}.rels")
            if rel.get("TargetMode") != "External"}
    document = _xml(package, f"{folder}/{main}")
    if editing and document.find("{*}modifyVerifier") is not None:
        raise DocumentError("Cannot edit a protected presentation.")
    seen = set()
    for index, item in enumerate(document.findall(selector), 1):
        name = posixpath.normpath(posixpath.join(folder, rels[item.get(_RID)])).lstrip("/")
        if name in seen or not name.startswith(folder + "/"):
            raise DocumentError("Invalid slide or sheet relationship.")
        seen.add(name)
        yield (f"Slide {index}" if suffix == ".pptx" else item.attrib["name"]), name


def _string(node):
    return "".join(t.text or "" for t in node.iter(_SHEET + "t"))


def _cells(root, sheet, shared):
    for cell in root.iter(_SHEET + "c"):
        kind = cell.get("t", "n")
        value = cell.findtext(_SHEET + "v")
        formula = cell.findtext(_SHEET + "f")
        if formula is not None:
            value = "=" + formula
        elif kind == "inlineStr":
            value = _string(cell)
        elif kind == "s":
            value = _string(shared[int(value)])
        elif kind == "b":
            value = "TRUE" if value == "1" else "FALSE"
        if value is not None:
            yield f"{sheet}!{cell.attrib['r']}=", value, cell


def _set_cell(cell, value, shared):
    from lxml import etree
    kind = cell.get("t", "n")
    if cell.find(_SHEET + "f") is not None or kind not in ("n", "s", "inlineStr"):
        raise DocumentError("Only plain text or number cells can be changed. Formulas are read-only.")
    if kind == "n":
        if not _number(value):
            raise DocumentError("Supply a plain number of at most 15 digits for a numeric cell.")
        cell.find(_SHEET + "v").text = value
        return
    # A shared string may have many references. Detach just this cell.
    old = cell.find(_SHEET + ("v" if kind == "s" else "is"))
    original = shared[int(old.text)] if kind == "s" else old
    if original.find(_SHEET + "r") is not None or len(value) > 32767:
        raise DocumentError("Cannot replace rich or oversized cell text.")
    inline = etree.Element(_SHEET + "is")
    text = etree.SubElement(inline, _SHEET + "t")
    text.set(_SPACE, "preserve")
    text.text = value
    cell.set("t", "inlineStr")
    cell.replace(old, inline)


def _paragraphs(root, ns):
    tokens = {ns + "tab": "\t", ns + "br": "\n", ns + "cr": "\n"}
    for paragraph in root.iter(ns + "p"):
        runs = [node for node in paragraph.iter() if node.tag == ns + "t" or node.tag in tokens]
        yield "", "".join(tokens.get(node.tag, node.text or "") for node in runs), runs


def _set_text(runs, start, old, new):
    if any(c in old + new for c in "\r\n\t"):
        raise DocumentError("Replace text within one line, without tabs or line breaks.")
    for run in runs:
        if run.tag not in (_WORD + "t", _DRAW + "t"):
            start -= 1  # A tab or break is one character in the read view.
            continue
        text = run.text or ""
        if start < len(text):
            if not text.startswith(old, start):
                break
            run.text = text[:start] + new + text[start + len(old):]
            if run.tag == _WORD + "t" and run.text != run.text.strip():
                run.set(_SPACE, "preserve")
            return
        start -= len(text)
    raise DocumentError("The match spans multiple text runs. Replace a smaller, uniformly formatted phrase.")


def _inspect(package, suffix, old=None, new=None):
    entries = package.infolist()
    names = set(package.namelist())
    if ("[Content_Types].xml" not in names or len(entries) > 2048 or len(names) != len(entries)
            or sum(entry.file_size for entry in entries) > 24 * 1024 * 1024
            or any(entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) for entry in entries)):
        raise DocumentError("Oversized or unsupported Office archive.")
    if old is not None and any(name.lower().startswith("_xmlsignatures/") for name in names):
        raise DocumentError("Cannot edit signed Office documents.")

    shared = list(_xml(package, "xl/sharedStrings.xml")) if "xl/sharedStrings.xml" in names else []
    lines = []
    size = 0
    changed = None
    for label, name in _parts(package, suffix, old is not None):
        root = _xml(package, name)
        if suffix == ".pptx":
            lines.append(label)
        if suffix == ".xlsx":
            items = _cells(root, label, shared)
        else:
            items = _paragraphs(root, _WORD if suffix == ".docx" else _DRAW)
        for prefix, value, node in items:
            size += len(prefix) + len(value) + 1
            if size > MAX_TEXT or len(lines) >= 50_000:
                raise DocumentError("Too much Office text or too many cells.")
            lines.append(prefix + value)
            if old is None:
                continue
            if prefix:  # Require the whole cell. Include its address to disambiguate.
                if old not in (value, prefix + value):
                    continue
                if changed:
                    raise DocumentError("Ambiguous cell. Include the address, e.g. Sheet1!B2=10.")
                if root.find(_SHEET + "sheetProtection") is not None:
                    raise DocumentError("Cannot edit a protected worksheet.")
                replacement = new.removeprefix(prefix)
                if replacement == value:
                    raise DocumentError("The cell already has that value.")
                _set_cell(node, replacement, shared)
                lines[-1] = prefix + replacement
            else:
                start = value.find(old)
                if start < 0:
                    continue
                if changed or value.find(old, start + 1) >= 0:
                    raise DocumentError("Ambiguous match. Use a unique phrase.")
                _set_text(node, start, old, new)
                lines[-1] = value.replace(old, new, 1)
            changed = name, root
    return lines, changed


def _office(suffix, data, content, old):
    from lxml import etree
    if data is None:
        candidate, expected = _create_office(suffix, content)
    else:
        with ZipFile(BytesIO(data)) as package:
            expected, changed = _inspect(package, suffix, old, content)
            if old is None:
                return "\n".join(expected)
            if not changed:
                raise DocumentError("No exact match. Use a unique phrase or a whole cell such as Sheet1!B2=10.")
            name, root = changed
            xml = etree.tostring(root.getroottree(), encoding="UTF-8", xml_declaration=True)
            output = BytesIO()
            with ZipFile(output, "w") as updated:
                updated.comment = package.comment
                for info in package.infolist():
                    updated.writestr(info, xml if info.filename == name else package.read(info))
            candidate = output.getvalue()
    with ZipFile(BytesIO(candidate)) as check:
        actual, _ = _inspect(check, suffix)
        if actual != expected:
            raise DocumentError("Office content changed unexpectedly on reopening.")
    return candidate
