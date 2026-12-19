"""Fetch pinned public PDFs and reproduce Raven's existing extraction and first read."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from raven.agent import documents
from raven.agent.loop import _format_tool_message
from raven.agent.tools import build_agent_session
from raven.paths import _DOCUMENTS_DIR, local_path


def manifest():
    return json.loads((HERE / "manifest.json").read_text())["documents"]


def checked_pdf(folder, doc, *, fetch=False):
    path = folder / (doc["id"] + ".pdf")
    if fetch and not path.exists():
        with NamedTemporaryFile(dir=folder, delete=False) as temp:
            staged = Path(temp.name)
        try:
            subprocess.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--max-time", "30", "--max-filesize", str(doc["bytes"]), "--output",
                            str(staged), doc["url"]], check=True)
            verify_pdf(staged, doc)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    else:
        verify_pdf(path, doc)
    return path


def verify_pdf(path, doc):
    if path.stat().st_size != doc["bytes"] or sha256(path.read_bytes()).hexdigest() != doc["sha256"]:
        raise ValueError(f"PDF does not match the frozen manifest: {doc['id']}")


def extract_pages(data):
    target = local_path(_DOCUMENTS_DIR)
    if not target.is_dir():
        raise RuntimeError("Install Raven's pinned document wheels first.")
    if str(target) not in sys.path:
        sys.path.insert(0, str(target))
    from pypdf import PdfReader, apply_configuration

    if len(data) > documents.MAX_BYTES:
        raise ValueError("PDF exceeds Raven's 4 MiB limit")
    with apply_configuration(jbig2dec_binary=None, page_tree_maximum_entries=documents.MAX_PAGES,
                             stream_decoding_work_maximum_length=24 * 1024 * 1024):
        return documents._pages(PdfReader(BytesIO(data), strict=True))


def inspect(folder, doc):
    path = checked_pdf(folder, doc)
    data = path.read_bytes()
    pages = extract_pages(data)
    assert len(pages) == doc["pages"], doc["id"]
    text = documents.document(".pdf", data)
    assert text == "\n\n".join(p.rstrip() or "[No extractable text]" for p in pages)
    agent = build_agent_session(folder)
    name = path.name
    args = json.dumps({"path": name})
    question = f"Read {name} and tell me the title."
    before_bound = agent.workspace.read_file(name)
    result, effect = agent.registry.dispatch("read_file", args, question=question, workspace_root=str(folder))
    if not result.ok:
        raise RuntimeError(result.error)
    tool_message = _format_tool_message(result, read=True)
    digest_message = tool_message
    if result.next_cursor:
        # Keep the logical position and range in the hash. Strip the snapshot's random check only here.
        position = result.next_cursor.rsplit(".", 1)[0]
        header, newline, body = result.output.partition("\n")
        header = header.replace(f' next cursor="{result.next_cursor}"', f' next cursor="{position}"', 1)
        digest_message = _format_tool_message(replace(result, output=header + newline + body), read=True)
    return dict(document=doc["id"], bytes=len(data), pdf_pages=len(pages),
                blank_text_pages=[i for i, text in enumerate(pages, 1) if not text.strip()],
                extracted_characters=sum(map(len, pages)), flattened_lines=len(text.splitlines()),
                file_output_bytes_before_bound=len(before_bound.output.encode()),
                tool_output_bytes=len(result.output.encode()), tool_output_truncated=result.truncated,
                model_tool_message_bytes=len(tool_message.encode()), effect=effect.status,
                tool_message_sha256=sha256(digest_message.encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fetch", "inspect"))
    parser.add_argument("--corpus", type=Path, default=HERE / "corpus")
    parser.add_argument("--split", choices=("development", "held-out", "all"), default="development")
    args = parser.parse_args()
    folder = args.corpus.resolve()
    docs = [doc for doc in manifest() if args.split in ("all", doc["split"])]
    if args.action == "fetch":
        folder.mkdir(parents=True, exist_ok=True)
        for doc in docs:
            print(checked_pdf(folder, doc, fetch=True).name, flush=True)
        return
    import platform
    rows = [inspect(folder, doc) for doc in docs]
    import pypdf
    print(json.dumps({"schema": 1, "split": args.split, "platform": platform.system(),
                      "python": platform.python_version(), "pypdf": pypdf.__version__,
                      "counts": dict(Counter(doc["kind"] for doc in docs)), "documents": rows}, indent=2))


if __name__ == "__main__":
    main()
