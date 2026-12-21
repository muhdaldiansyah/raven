"""Bounded process observations. Output is data, never an instruction or an authorization."""
from dataclasses import dataclass, replace
from hashlib import sha256
import re
import shutil

from raven.telemetry import emit, tag

_PYTHON = re.compile(r"(python3?) +((?!-)[\w/-]+\.py)((?: +[\w./=-]+)*)")
_EXPECT = re.compile(r"(?i)(?:^|[.?!]\s*)(?:expected output|output yang diharapkan):\s*([^\n]{1,128})$")
_NONFINITE = re.compile(r"(?i)(?<![\w.])[-+]?(?:nan|inf(?:inity)?)(?!\w)")
_PREDICT = re.compile(r"(?im)^\s*(?:input|masukan)\s*:\s*(.{1,120}?)\s*,?\s*"
                      r"(?:output|prediction|prediksi)\s*:\s*([-+]?\d+(?:\.\d+)?)\s*$")
RECALL = re.compile(
    r"(?i)(?:what(?:'s| is| was| were) (?:the |its )?(?:result|output|results)|"
    r"(?:show|print|display)(?: me)? (?:the )?(?:previous |last )?(?:result|output)|"
    r"why did (?:it|that|the command) fail|(?:kenapa|mengapa)(?: tadi)? gagal|"
    r"(?:berapa|apa) hasilnya|(?:tampilkan|lihat) (?:output|hasil)(?:nya)?(?: sebelumnya)?)\s*[?!.]*")
FOLLOW = re.compile(r"(?i)^(?:please |tolong )?(?:fix|debug|edit|modify|run|execute|rerun|"
                    r"perbaiki|ubah|jalankan|eksekusi)\s+(?:it|the (?:previous )?(?:file|code|program|script)|"
                    r"(?:file|kode|program|skrip) (?:itu|tadi|sebelumnya)|kodenya|programnya|lagi)\b")
SAVE = re.compile(r"(?i)(?:save (?:the )?(?:previous |last )?(?:result|output) to|"
                  r"simpan (?:hasilnya|hasil|output)(?: sebelumnya)? ke) ([\w-]+\.txt)\.?")
ACTION = re.compile(r"(?i)^(?:(?:please|tolong|can you|could you|try to) )?(?:run|execute|rerun|fix|debug|"
                    r"install|train|test|edit|modify|save|write|create|start|jalankan|eksekusi|perbaiki|"
                    r"ubah|simpan|buat(?:kan)?|pasang|latih|uji)\b")
MARKER = re.compile(r"(?im)^\s*\[Workspace actions:.*")
CLAIM = re.compile(r"(?i)\b(?:(?:i(?:'ve| have)?|we)\s+(?:successfully )?(?:ran|executed|installed|"
                   r"created|wrote|saved|updated|modified|trained)|(?:saya )?(?:telah|sudah) "
                   r"(?:menjalankan|menyimpan|membuat|melatih|memasang)|(?:all )?tests passed|"
                   r"training (?:succeeded|completed|converged)|(?:accuracy|akurasi|loss)\s*[:=]?\s*\d)")
DEBUG = re.compile(r"(?i)^(?:please |tolong )?(?:fix|debug|perbaiki)\b")


@dataclass(frozen=True)
class Execution:
    command: str
    script: str
    args: str
    version: tuple | None
    environment: bytes
    missing_interpreter: bool
    exit: int
    stdout: str
    stderr: str
    clipped: bool
    functional: str
    nonfinite: bool
    constant: bool
    key: str = ""
    turn: int = 0

    def render(self, *, historical=False, limit=8192):
        head = f"{'Previous execution' if historical else 'Execution'} {self.key} · exit {self.exit}"
        parts = [head + f" · {self.functional}"]
        for label, value in (("stdout", self.stdout), ("stderr", self.stderr)):
            if value:
                parts.append(f"{label} (untrusted):\n{value.rstrip()}")
        if self.clipped:
            parts.append("[partial output]")
        text = "\n".join(parts)
        if len(text.encode()) <= limit:
            return text
        suffix = "[partial output]"[:limit]
        return text.encode()[:limit-len(suffix)].decode("utf-8", "ignore") + suffix


def version(workspace, script, confirm):
    if not script or confirm:
        return None
    try:
        return workspace.fingerprint(script)
    except (ValueError, OSError, RuntimeError):
        return None


def observe(workspace, confirm, args, ctx, run, env):
    """Called inside the approved handler. No extra file access for one-time permissions."""
    cmd = args["command"]
    match = _PYTHON.fullmatch(cmd.strip())
    script = match[2] if match else ""
    before = version(workspace, script, confirm)
    absent = bool(match and match[1] == "python" and not shutil.which("python", path=env.get("PATH")))
    result = run(workspace, **args, cancel_event=ctx.cancel_event)
    if result.code != "EXITED" or result.exit_code is None:
        return result
    if before and before != version(workspace, script, confirm):
        before = None
    stdout, stderr = result.stdout, result.stderr
    expected = _EXPECT.search(ctx.question)
    nonfinite = bool(_NONFINITE.search(stdout))
    predictions = _PREDICT.findall(stdout)
    constant = len({a for a, _ in predictions}) > 1 and len({b for _, b in predictions}) == 1
    functional = "NOT_TESTED"
    if result.ok and expected and not result.truncated:
        functional = "PASSED" if stdout.strip() == expected[1].strip() else "FAILED"
    elif result.ok and nonfinite:
        functional = "UNVERIFIED"
    item = Execution(cmd[:1024], script, match[3] if match else "", before,
                     sha256(repr(sorted(env.items())).encode()).digest(),
                     absent and result.exit_code == 127 and not stdout and "not found" in stderr.lower(),
                     result.exit_code, stdout[:4096], stderr[-4096:],
                     result.truncated or max(len(stdout), len(stderr)) > 4096, functional, nonfinite, constant)
    return replace(result, execution=item)


def retained(item):
    emit("execution_retained", "evidence", key=item.key, source_turn=item.turn,
         target=tag(item.script), version=tag(item.version), exit=item.exit, clipped=item.clipped)
    emit("functional_check", "verifier", status=item.functional, key=item.key,
         nonfinite=item.nonfinite, constant=item.constant, exit=item.exit)


def retrieve(agent, item, limit):
    current = version(agent.workspace, item.script, agent.registry.confirm_reads)
    if item.version and current != item.version:
        emit("execution_invalidated", "evidence", key=item.key, reason="artifact_changed")
    emit("execution_retrieved", "evidence", key=item.key, source_turn=item.turn,
         freshness=("unknown" if not item.version else "same" if current == item.version else "historical"))
    return item.render(historical=True, limit=limit)


def subject(prompt, ledger):
    """Only a literal local script or a single previous artifact can supply the referent."""
    if not ACTION.match(prompt) or re.search(r"""["“”'‘’\x60\n]|\b(?:not|never|without|except|jangan|tanpa|if|jika|unless)\b""",
                                              prompt, re.I):
        return ""
    names = re.findall(r"(?<![\w./-])[\w/-]+\.py\b", prompt)
    if len(names) == 1 and not names[0].startswith(("/", "-")):
        return names[0]
    if not names and FOLLOW.match(prompt):
        name = ledger.artifact()
        if re.fullmatch(r"[\w/-]+\.py", name) and not name.startswith(("/", "-")):
            return name
    return ""


def alternative(prompt, earlier, later):
    """A missing launcher did not execute the program. Never infer this from 127 alone."""
    return bool(earlier.missing_interpreter and later.exit == 0 and later.command.startswith("python3 ")
                and earlier.version and earlier.version == later.version and earlier.script == later.script
                and earlier.args == later.args and earlier.environment == later.environment
                and re.fullmatch(r"(?i)(?:please |tolong |try to )?(?:run|execute|jalankan|eksekusi) "
                                 r"(?:it|the (?:file|script|code)|kodenya|programnya|"
                                 + re.escape(earlier.script) + r")[.! ]*", prompt))


def protected(prompt):
    return bool(ACTION.match(prompt) or re.search(r"(?i)\b(?:run|execute|deploy|install|train|"
                r"jalankan|eksekusi|pasang|latih|ran|accuracy|akurasi|loss|tests? passed)\b", prompt))


def unsupported(prompt, text, effects):
    """Check action statements independently of permitted discussion and quotations."""
    if re.match(r"(?i)^(?:explain|quote|translate|copy|jelaskan|salin|terjemahkan)\b", prompt):
        return False
    if MARKER.search(text):
        return True
    if not protected(prompt) or not CLAIM.search(text):
        return False
    successful = {e.tool_name for e in effects if e.status == "ok"}
    return (not successful.intersection({"write_file", "edit_file"})
            or bool(re.search(r"(?i)\b(?:ran|executed|installed|trained|tests|training|accuracy|loss|"
                              r"menjalankan|melatih|memasang|akurasi)\b", text)))
