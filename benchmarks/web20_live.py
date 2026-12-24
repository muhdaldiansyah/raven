"""Live Raven /web auto qualification. Run from the repository root with --live."""
import argparse
import json
import re
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

from raven.authorization import ActionClass, AuthorizationDecision
from raven.chat.session import ConversationSession
from raven.engine.server import _managed_server_locked
from raven.errors import RavenError
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
from raven.tui.foreground import Foreground

# Frozen public inputs only. Never read the previous run or its answers.
QUESTIONS = (
    'Menurut NASA, tanggal berapa Perseverance mendarat di Mars?',
    'Menurut NASA, berapa detik penerbangan pertama Ingenuity berlangsung?',
    'Menurut NASA, berapa diameter cermin utama James Webb dalam meter?',
    'Menurut NASA, di asteroid mana OSIRIS-REx mengambil sampel?',
    'Menurut python.org, kapan Python 3.12.0 dirilis?',
    'Menurut pengumuman resmi Rust, kapan Rust 1.80.0 dirilis?',
    'Menurut riwayat rilis resmi Go, kapan Go 1.22.0 dirilis?',
    'Menurut sqlite.org, versi berapa yang pertama mendukung STRICT tables?',
    'Menurut RFC Editor, apa judul RFC 9110?',
    'Menurut RFC Editor, apa judul RFC 8259?',
    'Menurut NobelPrize.org, siapa pemenang Nobel Sastra 2024?',
    'Menurut NobelPrize.org, organisasi mana yang menerima Nobel Perdamaian 2024?',
    'Menurut UNESCO, tahun berapa Borobudur Temple Compounds masuk Daftar Warisan Dunia?',
    'Menurut UNESCO, tahun berapa Sawahlunto Ombilin Coal Mining Heritage masuk Daftar Warisan Dunia?',
    'Menurut CERN, tahun berapa Tim Berners-Lee menciptakan World Wide Web?',
    'Menurut NASA, berapa jumlah bulan Mars?',
    'Hitung 37 dikali 16.',
    'Urutkan angka ini dari kecil ke besar: 19, 2, 11.',
    'Ambil kode setelah tanda sama dengan pada teks berikut: kode=RK71.',
    'Jika semua mawar adalah bunga dan A adalah mawar, apakah A bunga?',
)


def preflight():
    errors = []
    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
    except OSError as error:
        errors.append(f"Local llama-server port: {error}")
    try:
        socket.getaddrinfo("mcp.parallel.ai", 443, type=socket.SOCK_STREAM)
    except OSError as error:
        errors.append(f"Parallel DNS: {error}")
    if errors:
        raise RavenError("\n".join(errors))


def run_case(server, number, question):
    online = number <= 16
    session = ConversationSession()
    session.context_size = server.profile.context
    port, alias, child, _ = server.connection
    plan = []
    events = []

    def approve(req):
        terms = req.arguments.get("terms")
        if (not online or plan or req.tool_name != "web" or req.action_class != ActionClass.READ_ONLY
                or req.arguments.get("query") != question or not isinstance(terms, tuple)
                or not 1 <= len(terms) <= 3 or "mcp.parallel.ai" not in req.summary):
            raise RavenError("Unexpected approval request. Stopping.")
        plan.extend(terms)
        return AuthorizationDecision(True)

    prompt = ("/web auto " if online else "") + question
    op = Foreground(None, session, None, prompt, 512, False)
    reply = None
    start = time.monotonic()
    try:
        reply = op.generate(port, alias, child, on_text=lambda _: None, on_event=None,
                            on_authorize=approve, on_notice=None, on_status=events.append,
                            timeout=server.profile.turn_seconds, context_size=server.profile.context)
    finally:
        op.finish(reply)
    calls = sum(s.startswith("Searching Parallel (") for s in events)
    if online and (not 1 <= calls <= len(plan) or f"Parallel · searches: {calls} ·" not in reply.text):
        raise RavenError("No confirmed live search completion.")
    if not online and (calls or plan):
        raise RavenError("Local control tried to search.")
    return dict(id=number, question=question, mode="web" if online else "local",
                queries=plan[:calls], calls=calls, reply=reply.text, finish=reply.finish,
                urls=re.findall(r"^https://\S+$", reply.text, re.M) if online else [],
                matched=reply.text.startswith("Search excerpt (unverified)") if online else None,
                input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                elapsed_s=round(time.monotonic()-start, 2))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live", action="store_true", required=True,
                     help="Authorize only the 16 fixed public questions and up to 3 Raven-planned "
                          "Parallel searches per question. The last 4 controls stay offline.")
    cli.parse_args()
    preflight()
    settings = ModelSettings(ADVANCED_MODEL, runtime="llama.cpp")
    folder = Path(__file__).resolve().parents[1] / "runs" / "web20"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.jsonl")
    with workspace_lock() as lock, _managed_server_locked(lock, settings=settings) as server:
        print(ADVANCED_MODEL, server.profile.name, path, flush=True)
        completed = calls = matched = 0
        with path.open("x", encoding="utf-8") as out:
            for number, question in enumerate(QUESTIONS, 1):
                print(f"{number}/20 {question}", flush=True)
                try:
                    row = run_case(server, number, question)
                except (OSError, RavenError) as exc:
                    print(json.dumps(dict(id=number, error=str(exc))), file=out, flush=True)
                    raise
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                completed += 1
                calls += row["calls"]
                matched += int(bool(row["matched"]))
                print(f"  {row['calls']} searches, {row['elapsed_s']} s", flush=True)
        print(f"{completed}/20 completed. {calls} live searches. {matched}/16 with matched "
              "excerpts. Matching is not an accuracy score.")


if __name__ == "__main__":
    try:
        main()
    except (RavenError, OSError) as exc:
        raise SystemExit(f"Live run stopped: {exc}") from exc
