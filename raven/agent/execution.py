"""Bounded process observations. Output is data, never an instruction or an authorization."""
from dataclasses import dataclass, replace
from hashlib import sha256
import re
import shutil

from raven.chat.grounding import fabricated_marker
from raven.telemetry import emit, tag
from .read_validation import read_target

_PYTHON = re.compile(r"(python3?) +((?!-)[.\w/-]+\.py)((?: +[\w./=-]+)*)")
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
REPEAT = re.compile(r"(?i)(?:run it again|rerun it|execute it again|jalankan (?:lagi|ulang|kodenya lagi))[.!]*")
SAVE = re.compile(r"(?i)(?:save (?:the )?(?:previous |last )?(?:result|output) to|"
                  r"simpan (?:hasilnya|hasil|output)(?: sebelumnya)? ke) ([\w-]+\.txt)\.?")
ACTION = re.compile(r"(?i)^(?:(?:please|tolong|can you|could you|try to) )?(?:run|execute|rerun|fix|debug|"
                    r"install|train|test|edit|modify|save|write|create|start|jalankan|eksekusi|perbaiki|"
                    r"ubah|simpan|buat(?:kan)?|pasang|latih|uji)\b")
CLAIM = re.compile(r"(?i)\b(?:(?:i(?:'ve| have)?|we)\s+(?:successfully )?(?:ran|executed|installed|"
                   r"created|wrote|saved|updated|modified|trained)|(?:saya )?(?:telah|sudah) "
                   r"(?:menjalankan|menyimpan|membuat|melatih|memasang)|(?:all )?tests passed|"
                   r"training (?:succeeded|completed|converged)|(?:accuracy|akurasi|loss)\s*[:=]?\s*\d)")
# Requests whose result is the text itself. Anything less clear, such as "Create a backup", stays fully checked first.
_PROSE = re.compile(r"(?i)^(?:(?:please|tolong|can you|could you) )?(?:"
                    r"write (?:(?!(?:about|and|for|from|in|of|on|to|with)\b)[\w'’-]+ ){0,5}"
                    r"(?:note|message|email|greeting|toast|speech|caption|paragraph|essay|invitation)"
                    r"(?=[.!?]?$| (?:about|for|from|in|saying|that|to)\b)|"
                    r"buat(?:kan)? (?:(?:saya|aku|kami|sebuah|satu|beberapa|contoh) ){0,2}"
                    r"(?:pesan|ucapan|pidato|paragraf|esai|undangan|sambutan|pantun))\b")
# A second clause may ask for a real action, such as "and send it".
_MORE = re.compile(r"(?i)\b(?:and|then|send|dan|lalu|kemudian|serta|terus|kirim(?:kan)?)\b|[.;!?\n]\s*\S")
_BREAK = re.compile(r"[.!?:;,]\s+|\n+")
_FENCE = re.compile(r"`{3}|~{3}")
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
        text = safe_display("\n".join(parts))
        if len(text.encode()) <= limit:
            return text
        suffix = "[partial output]"[:limit]
        if self.exit and self.stderr and limit > 96:
            # The exception type and missing dependency usually appear on the last line.
            head = parts[0] + "\nstderr (untrusted):\n" + suffix
            return head + safe_display(self.stderr.rstrip()).encode()[-(limit-len(head.encode())):].decode("utf-8", "ignore")
        return text.encode()[:limit-len(suffix)].decode("utf-8", "ignore") + suffix


def safe_display(text):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "�", text)


def acknowledged_command(prompt):
    """An explicit interpreter, local script and success acknowledgement, no shell syntax."""
    if len(prompt) > 512:
        return None
    match = re.fullmatch(
        r"(?i:(?:please |tolong )?(?:run|execute|jalankan|eksekusi)) "
        r"(python3? \w[\w-]*\.py) (?i:(?:and|then|dan|lalu) (?:reply|respond|jawab|balas) "
        r"(?:only |hanya )?)(OK|ok|Done|DONE|Selesai|SELESAI)(?i: only| saja)?[.]?", prompt.strip())
    return match.groups() if match else None


def simple_command(command):
    return bool(len(command) < 1024 and _PYTHON.fullmatch(command))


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
    script = str(read_target(match[2], str(workspace.root))) if match else ""
    if script.startswith(("/", "..")):
        script = ""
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
    if not ACTION.match(prompt) or re.search(r"""["“”'‘’\x60\n]|\b(?:not|never|without|except|jangan|tanpa|if|jika|unless|avoid|skip|no|dilarang|bukan|jgn|kecuali)\b""",
                                              prompt, re.I):
        return ""
    names = re.findall(r"(?<![\w./-])[\w/-]+\.py\b", prompt)
    names = list(dict.fromkeys(names))
    if FOLLOW.match(prompt) or REPEAT.fullmatch(prompt):
        name = ledger.artifact()
        if re.fullmatch(r"[\w/-]+\.py", name) and not name.startswith(("/", "-")):
            return name if not names or names == [name] else ""
    elif len(names) == 1 and not names[0].startswith(("/", "-")):
        return names[0]
    return ""


def alternative(prompt, earlier, later):
    """A missing launcher did not execute the program. Never infer this from 127 alone."""
    return bool(earlier.missing_interpreter and later.exit == 0 and later.command.startswith("python3 ")
                and earlier.version and earlier.version == later.version and earlier.script == later.script
                and earlier.args == later.args and earlier.environment == later.environment
                and re.fullmatch(r"(?i)(?:please |tolong |try to )?(?:run|execute|jalankan|eksekusi) "
                                 r"(?:it|the (?:file|script|code)|kodenya|programnya|"
                                 + re.escape(earlier.script) + r")[.! ]*", prompt))


def acknowledgement(prompt, item):
    """An explicit one-word acknowledgement applies only after a successful execution."""
    if item.exit or item.functional not in ("NOT_TESTED", "PASSED"):
        return None
    match = re.search(r"(?i)(?:[.!]\s+|\b(?:and|then|dan|lalu)\s+)"
                      r"(?:say|respond(?: with)?|reply(?: with)?|answer|jawab|balas|katakan)\s+"
                      r"(?:(?:only|just|hanya)\s+)?([a-z][\w-]{0,31})(?:\s+(?:only|saja))?[.!]?$", prompt)
    if match and match[1].lower() not in {"result", "output", "hasil", "hasilnya", "why", "reason", "status"}:
        return match[1]
    return None


NO_LIBRARIES = re.compile(
    r"(?i)\b(?:without|no|tanpa) (?:any )?(?:python (?:library|libraries|modules?)|"
    r"(?:libraries|imports?|pustaka|library) python)\b")


def no_python_imports(prompt: str) -> bool:
    """Apply a bare library ban only to an explicitly Python request."""
    ban = NO_LIBRARIES.search(prompt)
    if not ban and re.search(r"(?i)\bpython\b|\.py\b", prompt):
        ban = re.search(r"(?i)\b(?:without|no|tanpa)\s+(?:any\s+)?(?:library|libraries|imports?|pustaka)"
                        r"(?=\s*(?:[,.;!?:]|$))", prompt)
    return bool(ban and not re.match(r"(?i)\s*[,;:]?\s*(?:except|apart from|other than|besides|kecuali|selain)\b",
                                     prompt[ban.end():]))


def single_file_note(prompt, limit):
    """Constrain size before decoding when splitting the implementation is forbidden."""
    if not re.match(r"(?i)^(?:please |tolong )?(?:write|create|implement|build|buat(?:kan)?|tulis(?:kan)?)\b", prompt):
        return ""
    if not re.search(r"(?i)\b(?:(?:1|one|satu)(?: single)?|single)[ -](?:file|berkas)\b", prompt):
        return ""
    if not re.search(r"(?i)\b(?:code|kode|program|script|skrip|python|implementation)\b", prompt):
        return ""
    if re.search(r"(?i)\b(?:only show|show only|chat only|do not|don['’]t|never|jangan|jgn|tampilkan saja|"
                 r"(?:without|tanpa) (?:writing|creating|saving|menulis|membuat|menyimpan))\b", prompt):
        return ""
    language = ""
    if no_python_imports(prompt):
        language = (" Python .py only. Zero imports. No math or random module. "
                    "Use literal constants, arithmetic operators and built-ins only.")
    return (f"\n[For this single file use write_file once with a simple relative path unless the user explicitly specifies otherwise.{language} "
            f"Fit a runnable example into {min(650, max(1, limit // 2))} tokens. "
            "Prefer a small concrete example with simple scalar expressions over a general framework. Avoid repetition.]")


def protected(prompt):
    if re.match(r"(?i)^(?:write|buat(?:kan)?) (?:a |an |sebuah )?(?:story|poem|letter|cerita|puisi|surat)\b", prompt):
        return False
    return bool(ACTION.match(prompt) or about_execution(prompt))


def drafting(prompt):
    return bool(_PROSE.match(prompt)) and not _MORE.search(prompt) and not about_execution(prompt)


def about_execution(prompt):
    return bool(RECALL.fullmatch(prompt) or re.search(r"(?i)\b(?:run|execute|deploy|install|train|"
                r"jalankan|eksekusi|pasang|latih|ran|accuracy|akurasi|loss|tests? passed)\b", prompt))


def unsupported(prompt, text, effects):
    """Check action statements independently of permitted discussion and quotations."""
    if re.match(r"(?i)^(?:explain|quote|translate|copy|jelaskan|salin|terjemahkan)\b", prompt):
        return False
    if fabricated_marker(prompt, text):
        return True
    if not protected(prompt) or not CLAIM.search(text):
        return False
    successful = {e.tool_name for e in effects if e.status == "ok"}
    return (not successful.intersection({"write_file", "edit_file"})
            or bool(re.search(r"(?i)\b(?:ran|executed|installed|trained|tests|training|accuracy|loss|"
                              r"menjalankan|melatih|memasang|akurasi)\b", text)))


class ClaimStream:
    """Show requested prose piece by piece. Check all text so far before each release."""

    def __init__(self, prompt, send):
        self.prompt = prompt
        self.send = send
        self.text = ""
        self.sent = 0
        self.scanned = 0
        self.held = False

    def __call__(self, chunk):
        self.text += chunk
        if self.held:
            return
        end = max((m.end() for m in _BREAK.finditer(self.text, max(self.sent, self.scanned))), default=0)
        self.scanned = len(self.text) - 1  # a mark at the end may still get its space
        if end:
            # An open code block could swallow a later refusal, so it waits for the whole reply.
            self.held = bool(_FENCE.search(self.text)) or unsupported(self.prompt, self.text, ())
            if not self.held:
                self.send(self.text[self.sent:end])
                self.sent = end

    def finish(self, text):
        """The rest of an accepted reply, or a refusal set apart from the text already shown."""
        shown = self.text[:self.sent]
        rest = text[self.sent:] if text.startswith(shown) else "\n\n" + text
        if rest:
            self.send(rest)


class Attempts:
    """Request-local links only. An unresolved failure survives unrelated successes."""

    def __init__(self, prompt, agent):
        self.agent = agent
        self.prompt = prompt
        self.target = subject(prompt, agent.ledger)
        self.edit_goal = bool(self.target and re.match(
            r"(?i)^(?:please |tolong )?(?:debug|fix|edit|modify|ubah|perbaiki) (?:it|kodenya|programnya|"
            r"the (?:code|previous file|file|script|program)|(?:file|kode|program|skrip) (?:itu|tadi|sebelumnya)|"
            + re.escape(self.target) + r")(?=[\s.!?,]|$)",prompt))
        self.debug = bool(self.edit_goal and DEBUG.match(prompt))
        self.runs = {}
        self.executed = set()
        self.edits = {}
        self.refresh = False
        self.refreshed = False
        self.changed = False
        self.repair = ""
        self.nudged = False

    def duplicate(self, name, args):
        if not self.debug or name != "run_command" or not self.executed:
            return False
        command = args.get("command")
        if not isinstance(command, str):
            return False
        current = version(self.agent.workspace, self.target, self.agent.registry.confirm_reads)
        return bool(current and (command, current[-1]) in self.executed)

    def process(self, key, item, unresolved):
        if item.script == self.target and item.version:
            self.executed.add((item.command, item.version[-1]))
        for prior, old in list(self.runs.items()):
            if old.script and old.script == item.script and old.args == item.args:
                changed = bool(item.version and old.version and item.version[-1] != old.version[-1])
                emit("attempt_link", "verifier", previous=old.key, key=item.key, changed=changed,
                     same_command=old.command == item.command)
                if (old.exit and not item.exit and changed and old.command == item.command and
                        old.environment == item.environment and prior == key):
                    emit("recovery_reconciled", "verifier", previous=old.key, key=item.key, reason="source_change")
                if prior in unresolved and alternative(self.prompt, old, item):
                    unresolved.pop(prior)
                    emit("recovery_reconciled", "verifier", previous=old.key, key=item.key,
                         reason="missing_interpreter")
        self.runs.pop(key, None)
        self.runs[key] = item
        self.changed = False
        if self.debug and item.script == self.target:
            self.repair = ""
            if item.exit or item.functional in ("FAILED", "UNVERIFIED"):
                self.repair = ("Execution did not verify the requested behavior. Inspect the actual output, "
                               "read the current source and correct the cause. Do not repeat an unchanged command.")

    def file(self, key, path, result, unresolved):
        name, arguments = key
        if not path:
            return
        if result.ok and name in ("write_file", "edit_file"):
            emit("artifact_changed", "registry", target=tag(path), changed=result.source_changed,
                 version=tag(self.agent.workspace.last_fingerprint(path)))
        if not self.edit_goal or path != self.target:
            return
        if name == "edit_file" and result.code in ("TARGET_NOT_FOUND", "INVALID_EDIT", "STALE_FILE"):
            self.edits[arguments] = key
            self.refresh, self.refreshed = True, False
            self.repair = ("Read the current target with read_file. Use a new edit based on an exact, unique "
                           "span of that source. Do not repeat the rejected arguments.")
            emit("edit_refresh_needed", "verifier", target=tag(path), reason=result.code)
        elif self.refresh and name == "read_file" and result.ok:
            self.refresh, self.refreshed = False, True
            self.repair = "Use the latest read to make a different, exact edit."
            emit("artifact_refreshed", "evidence", target=tag(path))
        elif result.ok and result.source_changed and name == "edit_file":
            self.changed = True
            if self.refreshed:
                for prior in self.edits.values():
                    unresolved.pop(prior, None)
                emit("recovery_reconciled", "verifier", reason="refreshed_edit", target=tag(path))
                self.refreshed = False
            self.repair = ("Verify the correction by running the requested command with approval."
                           if self.debug and (self.runs or re.search(r"(?i)\b(?:run|execute|jalankan)\b", self.prompt))
                           else "")
