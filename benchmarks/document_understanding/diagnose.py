"""Development-only evidence availability checks. No inference or held-out data."""
import argparse
import csv
from io import BytesIO
import json
import re
import subprocess
import unicodedata

import run
from audit import HERE, checked_pdf, extract_pages, manifest
from page_windows import page_lines
from raven.agent import conversation_agent, documents
from raven.agent.registry import MAX_TOOL_OUTPUT_BYTES, bound_tool_output
from raven.chat.history import neutralize

# Frozen line anchors for pypdf 7.4. These identify specific passages, not every
# possible correct citation. Scans and the unlabelled diagram have no text anchor.
ANCHORS = {
    "NA1": [33], "NA2": [36, 37, 38, 39], "NA3": [28, 59], "NA4": [83, 84, 85],
    "AT1": [119, 120], "AT2": [], "AT3": [303, 307, 317], "AT4": [114, 174],
    "JS1": [227, 228, 229], "JS2": [205, 206, 207], "JS3": [259, 260], "JS4": [51, 159, 160],
    "H31": [313], "H32": [1134, 1135, 1638], "H33": [1523, 1524, 1525, 1526, 1527],
    "H34": [985, 986], "FR1": [5], "FR2": [64, 65, 82], "FR3": [252, 274], "FR4": [180, 183],
    "JK1": [], "JK2": [], "JK3": [], "JK4": [],
}


def reference_pages(pages, question, original, *, disambiguate):
    """Try explicit numbered references while keeping the three-page budget."""
    labels = re.findall(r"\b(figure|table|section)\s+(\d+(?:\.\d+)*)", question.casefold())
    hits = []
    for kind, number in labels:
        prefix = "" if kind == "section" else kind + r"\s+"
        heading = re.compile(r"^\s*" + prefix + re.escape(number) + r"\.?(?:\s|:)", re.I | re.M)
        candidates = [i for i, page in enumerate(pages, 1) if heading.search(page)]
        # A heading may also occur in the table of contents. Prefer a match
        # the existing selector already places in the evidence window.
        if disambiguate:
            candidates.sort(key=lambda n: n not in original)
        hits.extend(candidates[:1])
    # A referenced section can continue past the page on which its heading occurs.
    continuation = [n + 1 for n in hits if n < len(pages)]
    ranked = list(dict.fromkeys(hits + continuation + original))
    return sorted(ranked[:run.PAGE_COUNT])


def verify_cursor(path, pages):
    """Compare actual authorized tool bodies with independent page/line pairs."""
    agent = conversation_agent(path.parent)
    expected = page_lines(pages)
    args = {"path": path.name}
    reads = largest = index = offset = 0
    warned = set()
    while True:
        result, _ = agent.registry.dispatch(
            "read_file", json.dumps(args), authorizer=run.read_policy(path.name),
            question=f"Read {path.name}", workspace_root=str(path.parent))
        if not result.ok:
            raise RuntimeError(result.error)
        reads += 1
        largest = max(largest, len(result.output.encode()))
        assert largest <= MAX_TOOL_OUTPUT_BYTES
        header, *body = result.output.splitlines()
        markers = []
        first = index
        for row in body:
            if row.startswith("[Physical PDF page "):
                continue
            page, text = expected[index]
            if not markers or markers[-1][0] != page:
                markers.append((page, index + 1))
            prefix = str(index + 1) + (f"+{offset}" if offset else "") + ": "
            assert row.startswith(prefix), (path.name, index + 1)
            part = row[len(prefix):]
            assert text.startswith(part, offset) and (part or not text), (path.name, index + 1)
            offset += len(part)
            if offset == len(text):
                index += 1
                offset = 0
        assert markers and tuple(markers) == result.pdf_pages
        labels = re.findall(r"\[Physical PDF page (\d+) of (\d+)\]( \[Reading order uncertain\])?",
                            result.output)
        assert [(int(p), int(n)) for p, n, _ in labels] == [(p, len(pages)) for p, _ in markers]
        warned.update(int(p) for p, _, warning in labels if warning)
        assert index - first + bool(offset) <= 200
        assert result.truncated == bool(result.next_cursor)
        if not result.next_cursor:
            assert " EOF " in header and index == len(expected) and not offset
            return dict(reads=reads, verified_lines=index, max_output_bytes=largest, flagged_pages=sorted(warned))
        assert f'next cursor="{result.next_cursor}"' in header
        args["cursor"] = result.next_cursor


def window(name, lines, start):
    """Replay the pre-cursor tool to preserve the historical fixed-stride comparison."""
    end = min(start + 199, len(lines))
    header = f"File: {name} (lines {start}-{end} of {len(lines)})"
    numbered = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
    clipped, _ = bound_tool_output("\n".join([header, *numbered]))
    complete = set()
    for i, (expected, actual) in enumerate(zip(numbered, clipped.splitlines()[1:]), start):
        if actual != neutralize(expected.replace("\0", "")):
            break
        complete.add(i)
    return clipped, complete


def pagination(name, lines, read, *, resume):
    """Count missing complete lines under two possible continuation strategies."""
    start, reads, covered = 1, 0, set()
    while start <= len(lines):
        complete = read(start)
        if not complete:
            raise ValueError(f"{name} line {start} exceeds the tool budget")
        covered.update(complete)
        reads += 1
        start = max(complete) + 1 if resume else start + 200
    return {"reads": reads, "missing_complete_lines": len(lines) - len(covered)}


def normative_counts(pages):
    # Proxy for misplaced formatting runs. An isolated keyword need not imply a wrong answer.
    keyword = r"(?:MUST(?: NOT)?|SHOULD(?: NOT)?|MAY|REQUIRED|SHALL(?: NOT)?|RECOMMENDED|OPTIONAL)"
    detached = re.compile(rf"{keyword}(?:\s+{keyword})*")
    markers = [line.strip() for page in pages for line in page.splitlines() if detached.fullmatch(line.strip())]
    page21 = " ".join(unicodedata.normalize("NFKC", pages[20]).split())
    return {"keyword_only_lines": len(markers),
            "inline_permission_p21": "An endpoint MAY send multiple GOAWAY frames" in page21,
            "inline_prohibition_p21": "in each frame MUST NOT be greater than" in page21}


def compare_order(path, pages):
    from pypdf import PdfReader, apply_configuration
    with apply_configuration(jbig2dec_binary=None, page_tree_maximum_entries=documents.MAX_PAGES,
                             stream_decoding_work_maximum_length=24 * 1024 * 1024):
        reader = PdfReader(BytesIO(path.read_bytes()), strict=True)
        layout = [page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
                  for page in reader.pages]
    poppler = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, check=True,
                             timeout=30).stdout.decode().rstrip("\f").split("\f")
    if len(poppler) != len(pages):
        raise ValueError("Unexpected physical page count in Poppler output")
    return {"pypdf_plain": normative_counts(pages), "pypdf_layout": normative_counts(layout),
            "poppler_layout": normative_counts(poppler)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-reads", action="store_true",
                        help="Reconstruct all development documents through authorized read_file cursors")
    args = parser.parse_args()
    with (HERE / "development.tsv").open(newline="") as source:
        cases = list(csv.DictReader(source, delimiter="\t"))
    if set(ANCHORS) != {case["id"] for case in cases}:
        raise ValueError("Line anchors must match the development questions")
    report = {"split": "development", "page_budget": run.PAGE_COUNT, "documents": {}, "cases": []}
    for doc in manifest():
        if doc["split"] != "development":
            continue
        path = checked_pdf(HERE / "corpus", doc)
        pages = extract_pages(path.read_bytes())
        lines = "\n\n".join(text.rstrip() or "[No extractable text]" for text in pages).splitlines()

        def read(start):
            return window(path.name, lines, start)[1]

        available = read(1)
        if any(len(page.encode()) > run.PAGE_TEXT_BYTES for page in pages):
            raise ValueError("Page-level analysis requires checking text clipping for oversized pages")
        report["documents"][doc["id"]] = dict(pages=len(pages), lines=len(lines),
                                               last_complete_line=max(available, default=0),
                                               fixed_stride=pagination(path.name, lines, read, resume=False),
                                               complete_lines=pagination(path.name, lines, read, resume=True))
        if args.verify_reads:
            report["documents"][doc["id"]]["production_cursor"] = verify_cursor(path, pages)
        if doc["id"] == "http3":
            report["rfc_reading_order"] = compare_order(path, pages)
        for case in cases:
            if case["document"] != doc["id"]:
                continue
            required = [int(n) for n in case["pdf_pages"].split(",")]
            anchors = ANCHORS[case["id"]]
            for line in anchors:
                if not 1 <= line <= len(lines) or not lines[line - 1].strip():
                    raise ValueError(f"Invalid line {line} for {case['id']}")
            original = run.select_pages(pages, case["question"])
            first_heading = reference_pages(pages, case["question"], original, disambiguate=False)
            preferred = reference_pages(pages, case["question"], original, disambiguate=True)
            report["cases"].append(dict(case=case["id"], required=required, original=original,
                                        first_heading=first_heading, preferred=preferred, anchors=anchors,
                                        first_read=set(anchors) <= available if anchors else None))
    for method in ("original", "first_heading", "preferred"):
        report[method + "_misses"] = [item["case"] for item in report["cases"]
                                      if not set(item["required"]) <= set(item[method])]
    import pypdf
    report["pypdf"] = pypdf.__version__
    report["poppler"] = subprocess.run(["pdftotext", "-v"], capture_output=True, text=True,
                                        check=True).stderr.splitlines()[0]
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
