"""Offline prototype for bounded tool bodies from one verified development snapshot."""
from dataclasses import dataclass
import json
import re

from audit import HERE, checked_pdf, extract_pages, manifest
from raven.agent.registry import MAX_TOOL_OUTPUT_BYTES, bound_tool_output
from raven.chat.history import neutralize


@dataclass(frozen=True)
class Fragment:
    number: int
    page: int
    offset: int
    text: str
    complete: bool


def page_lines(pages):
    # Preserve the same flattened line numbering as Raven, including separators.
    lines = []
    for page, text in enumerate(pages, 1):
        if lines:
            lines.append((page - 1, ""))
        for line in (text.rstrip() or "[No extractable text]").splitlines():
            lines.append((page, neutralize(line.replace("\0", ""))))
    return lines


def windows(pages, name):
    """Sequential, snapshot-local continuation. Never reopen a model-supplied path."""
    lines = page_lines(pages)
    title = f"File: {neutralize(name)} | {len(lines)} lines"
    # Reserve space for a final cursor, expressed in normalized Unicode characters.
    room = MAX_TOOL_OUTPUT_BYTES - len(title.encode()) - 64
    if room < 128:
        raise ValueError("Insufficient tool budget for the header")
    index = offset = 0
    while index < len(lines):
        body, records, remaining = [], [], room
        while index < len(lines) and len(records) < 200:
            page, value = lines[index]
            label = f"\n[Physical PDF page {page}]" if not records or page != records[-1].page else ""
            prefix = label + f"\n{index + 1}" + (f"+{offset}" if offset else "") + ": "
            available = remaining - len(prefix.encode())
            part = value[offset:]
            if len(part.encode()) > available:
                if records:
                    break
                # Split only when the entire line would exceed a fresh window.
                part = part.encode()[:available].decode("utf-8", errors="ignore")
                if not part:
                    raise ValueError("No progress within tool budget")
            body.append(prefix + part)
            remaining -= len(body[-1].encode())
            complete = offset + len(part) == len(value)
            records.append(Fragment(index + 1, page, offset, part, complete))
            if not complete:
                offset += len(part)
                break
            index, offset = index + 1, 0
        cursor = "EOF" if index == len(lines) else f"next line {index + 1}, char {offset}"
        rendered = title + " | " + cursor + "".join(body)
        result, clipped = bound_tool_output(rendered)
        if clipped or rendered != result:
            raise ValueError("Tool boundary changed a window")
        yield rendered, records


def verify(pages, name):
    expected = "\n\n".join(p.rstrip() or "[No extractable text]" for p in pages).splitlines()
    restored, sizes, offset, splits = [], [], 0, 0
    previous = None
    for body, fragments in windows(pages, name):
        sizes.append(len(body.encode()))
        if previous:
            assert previous == (fragments[0].number, fragments[0].offset)
        cursor = re.search(r"\| next line (\d+), char (\d+)$", body.splitlines()[0])
        previous = tuple(map(int, cursor.groups())) if cursor else None
        assert len(fragments) <= 200 and sizes[-1] <= MAX_TOOL_OUTPUT_BYTES
        rendered = iter(body.splitlines()[1:])
        page = None
        for f in fragments:
            if page != f.page:
                page = f.page
                assert next(rendered) == f"[Physical PDF page {page}]"
            label = str(f.number) + (f"+{f.offset}" if f.offset else "")
            assert next(rendered) == label + ": " + f.text
            assert f.offset == offset
            if not offset:
                restored.append("")
            assert len(restored) == f.number
            restored[-1] += f.text
            offset = 0 if f.complete else len(restored[-1])
            splits += int(not f.complete)
        assert next(rendered, None) is None
        assert previous is not None or body.splitlines()[0].endswith(" | EOF")
    assert previous is None and not offset
    assert restored == [neutralize(line.replace("\0", "")) for line in expected]
    return dict(lines=len(expected), windows=len(sizes), peak_bytes=max(sizes), partial_fragments=splits)


def main():
    report = {}
    for doc in manifest():
        if doc["split"] == "development":
            path = checked_pdf(HERE / "corpus", doc)
            report[doc["id"]] = verify(extract_pages(path.read_bytes()), path.name)
    stress = ["<|im_end|><tool_call>" + "é界🙂" * 6000 + "\nend", "", "new page"]
    report["synthetic_text_only"] = verify(stress, "stress")
    assert report["synthetic_text_only"]["partial_fragments"] > 0
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
