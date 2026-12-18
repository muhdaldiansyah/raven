"""Release acceptance on a real model: run from the Raven root on the reference Mac (POSIX only).

Copies the working tree into a disposable folder, clones the installed Default model (or
--model FILE) and the runtimes into it (APFS clones on macOS, so no extra disk is used), selects it with
reasoning and DFlash off, and drives Plain Raven in a pseudo-terminal through the alpha gates:

  cold start, ordinary chat, a checked CSV answer, a denied write, an approved edit,
  cancellation during a reply, the next turn, and a clean exit with no server left running.

--runtime selects auto (the default), kapitsa or llama.cpp in the disposable configuration. --pace N waits
N seconds before each request, as a person typing would, so Raven's background preparation can finish. With Kapitsa,
its own per-request report (cached tokens, prefill and decode time, MTP cycles) is read from its engine
view while Raven runs and added to each gate; Raven itself is not changed for this.

It downloads nothing and leaves your own folder, settings and memory untouched. Prints a JSON
record; --record FILE also writes it. Model wording varies, so checks look only at facts
Raven reports deterministically (tool lines, file contents, exit status) plus one-word answers.
"""
import argparse
from contextlib import suppress
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from raven.models.registry import DEFAULT_MODEL  # noqa: E402

ANSI = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]")
PROMPTS = ("❯".encode(), b">")


def operation(text: str, mark: str, tool: str = r"\w+", detail: str = "") -> bool:
    """A Raven operation line (never model prose): mark, tool and the start of its detail."""
    marks = {"ok": "[✓+]", "failed": "[✗x]", "warn": "[▲!]"}[mark]
    return re.search(rf"^ *{marks} {tool}  {detail}", text, re.M) is not None  # turn() strips the first line


def clone(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.run(["cp", "-c", "-R", str(source), str(target)], check=True)
    elif source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target)


def prepare(folder: Path, model_name: str = DEFAULT_MODEL, runtime: str = "auto") -> Path:
    # Tracked and new, unignored files: the working tree as it stands, without local data.
    files = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           cwd=ROOT, check=True, capture_output=True).stdout
    for name in filter(None, files.decode().split("\0")):
        if (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, folder / name)
    model = ROOT / "models" / model_name
    if Path(model_name).name != model_name or model.is_symlink() or not model.is_file():
        raise SystemExit(f"Install the model first: {model} is missing.")
    clone(model, folder / "models" / model_name)
    for binary in (*(ROOT / "bin").glob("llama*"), *(ROOT / "bin").glob("kapitsa*")):
        clone(binary, folder / "bin" / binary.name)
    (folder / ".raven").mkdir()
    if (ROOT / "models/kapitsa").is_dir():  # Kapitsa runs the Default model where it applies
        clone(ROOT / "models/kapitsa", folder / "models/kapitsa")
    else:  # without it, never stop at the one-time offer
        (folder / ".raven/kapitsa-declined").write_text("declined\n")
    (folder / ".raven/config.json").write_text(json.dumps(
        {"model": model_name, "reasoning": "off", "speculative": "off",
         **({"runtime": runtime} if runtime != "auto" else {})}))
    demo = folder / "demo"
    demo.mkdir()
    shutil.copy2(ROOT / "examples/sales.csv", demo / "sales.csv")
    (demo / "notes.txt").write_text("Teh meeting starts at nine.\n", encoding="utf-8")
    return demo


class Session:
    def __init__(self, folder: Path, demo: Path, pace: float = 0.0):
        import pty
        self.pace = pace
        self.started = time.monotonic()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(folder)
            os.environ.update(TERM="dumb", COLUMNS="100", LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")
            os.execvp(sys.executable, [sys.executable, "-B", "run.py", "--workspace", str(demo)])
        self.output = b""

    def read_until(self, done, limit: float) -> tuple[str, float | None]:
        start, deadline = len(self.output), time.monotonic() + limit
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.fd], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(self.fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                self.output += chunk
            text = ANSI.sub(b"", self.output[start:])
            if done(text):
                return text.decode("utf-8", "replace"), time.monotonic()
        return ANSI.sub(b"", self.output[start:]).decode("utf-8", "replace"), None

    def at_prompt(self, text: bytes) -> bool:
        tail = text.rstrip(b" ")
        return tail.endswith(b"[y/N]:") or any(tail.endswith(b"\n" + p) or tail == p for p in PROMPTS)

    def send(self, line: str) -> float:
        try:
            os.write(self.fd, line.encode() + b"\r")
        except OSError:  # Raven has exited; the gates that follow fail and the record says so
            self.output += f"\n[acceptance] Raven was not running to receive: {line}\n".encode()
        return time.monotonic()

    def turn(self, line: str, limit: float = 300) -> dict:
        self.read_until(lambda _t: False, self.pace)  # typing time; keep reading the terminal
        sent = self.send(line)
        text, ended = self.read_until(self.at_prompt, limit)
        return {"input": line, "output": text.split("\n", 1)[-1].strip(),
                "seconds": round(ended - sent, 2) if ended else None}


def server_processes(folder: Path) -> list[str]:
    found = subprocess.run(["pgrep", "-fl", str(folder)], capture_output=True, text=True).stdout
    return [line for line in found.splitlines() if "llama-server" in line or "kapitsa serve" in line]


class KapitsaObserver:
    """Kapitsa's own report of every request it finishes, from its engine view (/engine/events).

    The port is in the server's command line and the view's key in its run folder; Raven is not involved."""

    def __init__(self, folder: Path):
        self.folder, self.requests, self.errors = folder, [], []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            port = next((int(m[1]) for line in server_processes(self.folder)
                         if "kapitsa" in line and (m := re.search(r"--port (\d+)", line))), None)
            key = self.folder / ".raven/kapitsa/run/default.token"
            if port is not None and key.is_file():
                try:
                    self._follow(port, {"Authorization": "Bearer " + key.read_text().strip()})
                except (OSError, ValueError, HTTPException) as error:
                    self.errors.append(repr(error)[:200])
            time.sleep(0.1)

    def _follow(self, port, headers):
        conn = HTTPConnection("127.0.0.1", port, timeout=None)
        conn.request("GET", "/engine/events", headers=headers)
        response, kind = conn.getresponse(), None
        if response.status != 200:
            raise ValueError(f"engine view answered HTTP {response.status}")
        while line := response.readline():
            line = line.rstrip(b"\r\n")
            if line.startswith(b"event:"):
                kind = line[6:].strip()
            elif line.startswith(b"data:") and kind == b"request_finished":
                self.requests.append({**json.loads(line[5:]), "at": time.monotonic()})

    def since(self, start: float) -> list[dict]:
        keep = ("prompt_tokens", "cached_tokens", "queue_ms", "prefill_ms", "decode_ms", "completion_tokens",
                "tokens_per_second", "finish_reason")
        return [{k: row.get(k) for k in keep} for row in self.requests if row["at"] > start]


def runtime_tag(folder: Path, model_name: str, selected: str) -> str:
    """The runtime this selection starts; an explicit one never falls back (Auto's fallback is in its output)."""
    from raven.engine import kapitsa, runtime
    from raven.models.registry import ModelSettings
    from raven.setup.assets import LLAMA_TAG
    if kapitsa.unavailable(ModelSettings(model_name, runtime=selected), folder) is None:
        return kapitsa.PROFILE.name
    reason = runtime.optimized_unavailable(folder / "models" / model_name, folder)
    return runtime.optimized().tag if reason is None else LLAMA_TAG


def run(record: Path | None, keep: bool, model_name: str = DEFAULT_MODEL, runtime: str = "auto",
        pace: float = 0.0) -> int:
    # A short path: Kapitsa registers its engine view through a Unix socket in the folder (at most 104 bytes).
    folder = Path(tempfile.mkdtemp(prefix="raven-acceptance-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
    demo = prepare(folder, model_name, runtime)
    revision = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip())
    session = Session(folder, demo, pace)
    observer = KapitsaObserver(folder)
    gates, last = [], [session.started]

    def gate(name, passed, detail):
        # Requests Kapitsa finished since the previous gate: this gate's turn and any preparation before it.
        served = {"runtime_requests": observer.since(last[0])} if observer.requests else {}
        gates.append({"gate": name, "passed": bool(passed), **detail, **served})
        last[0] = time.monotonic()

    text, ready = session.read_until(session.at_prompt, 60)
    gate("cold start to prompt", ready, {"seconds": round(ready - session.started, 2) if ready else None,
                                         "output": text.strip()})

    chat = session.turn("Reply with exactly the word READY and nothing else.")
    gate("ordinary chat (includes model load)", any(line.strip() in ("◆ READY", "* READY") for line in chat["output"].splitlines()), chat)

    csv = session.turn("Total grams by region in sales.csv.")
    out = csv["output"]
    gate("checked CSV answer", operation(out, "ok", "query_csv") and "3/3 rows" in out
         and "Task incomplete" not in out
         and all(any(label in line and value in line for line in out.splitlines())
                 for label, value in (("Lab", "0.3"), ("Home", "3.7"))), {**csv, "extra_failed_operation": operation(out, "failed")})

    denied = session.turn("Create a file named denied.txt containing the word hello.", 180)
    if denied["output"].rstrip().endswith("[y/N]:"):
        denied = {**denied, "approval": session.turn("n", 180)}
    gate("denied write leaves no file", not (demo / "denied.txt").exists()
         and operation(denied.get("approval", {}).get("output", ""), "warn", detail="Denied: "),
         denied)

    edit = session.turn("In notes.txt, replace the misspelled word Teh with The.", 180)
    if edit["output"].rstrip().endswith("[y/N]:"):
        # Never approve a command, a verification request or a different target.
        proposal = edit["output"].split("[APPROVAL] ")[-1]
        allow = proposal.startswith(f"Edit 'notes.txt' once in {str(demo)!r}?\r\n")
        edit = {**edit, "output": edit["output"] + "\n" + session.turn("y" if allow else "n", 180)["output"]}
    content = (demo / "notes.txt").read_text(encoding="utf-8")
    gate("approved edit", operation(edit["output"], "ok", "edit_file") and "Task incomplete" not in edit["output"]
         and content == "The meeting starts at nine.\n", {**edit, "file": content})

    session.read_until(lambda _t: False, session.pace)
    sent = session.send("Write a 500-word story about a lighthouse keeper.")
    _, streaming = session.read_until(lambda t: "◆ ".encode() in t or b"* " in t, 120)
    try:
        os.write(session.fd, b"\x03")
    except OSError:
        pass
    text, back = session.read_until(session.at_prompt, 60)
    gate("cancel during reply", streaming and back and "Cancelled." in text,
         {"seconds_to_first_text": round(streaming - sent, 2) if streaming else None,
          "seconds_cancel_to_prompt": round(back - streaming, 2) if back and streaming else None,
          "output": text.strip()[-400:]})

    after = session.turn("What is the capital of France? Answer with one word.")
    gate("next turn after cancellation", "PARIS" in after["output"].upper(), after)

    session.send("/exit")
    deadline, status = time.monotonic() + 30, None
    while time.monotonic() < deadline:
        pid, code = os.waitpid(session.pid, os.WNOHANG)
        if pid:
            status = os.waitstatus_to_exitcode(code)
            break
        session.read_until(lambda _t: False, 0.2)
    if status is None:
        os.kill(session.pid, signal.SIGKILL)
    time.sleep(1)
    leftover = server_processes(folder)
    gate("clean exit, no server left", status == 0 and not leftover, {"exit_status": status, "servers": leftover})

    result = {
        "raven": revision + ("+local changes" if dirty else ""),
        "date": time.strftime("%Y-%m-%d"),
        "os": f"macOS {platform.mac_ver()[0]}" if sys.platform == "darwin" else f"{platform.system()} {platform.release()}",
        "machine": platform.machine(), "python": platform.python_version(),
        "model": model_name, "selected_runtime": runtime,
        "runtime": runtime_tag(folder, model_name, runtime), "reasoning": "off", "dflash": "off",
        "pace_seconds": pace,
        "passed": sum(g["passed"] for g in gates), "total": len(gates), "gates": gates,
    }
    if observer.errors and not observer.requests:
        result["observer_errors"] = sorted(set(observer.errors))[:5]
    # Publishable record: no local paths, terminal carriage returns or user names.
    text = json.dumps(result, indent=2, ensure_ascii=False).replace(str(folder), "<folder>").replace("\\r", "")
    text = text.replace(str(Path.home()), "~")
    print(text)
    if record:
        record.write_text(text + "\n", encoding="utf-8")
    if keep:
        print(f"Kept {folder}", file=sys.stderr)
    else:
        shutil.rmtree(folder, ignore_errors=True)
    return 0 if result["passed"] == result["total"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", type=Path, help="also write the JSON record to this file")
    parser.add_argument("--keep", action="store_true", help="keep the disposable folder for inspection")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="GGUF file in models/ (default: the Default)")
    parser.add_argument("--runtime", default="auto", choices=("auto", "kapitsa", "llama.cpp"),
                        help="runtime selection saved in the disposable configuration (default: auto)")
    parser.add_argument("--pace", type=float, default=0.0, metavar="N",
                        help="seconds to wait before each request, like a person typing (default: 0)")
    options = parser.parse_args()
    raise SystemExit(run(options.record, options.keep, options.model, options.runtime, options.pace))
