"""Optional process-local event tap. Only the daemon touches client sockets."""
from collections import deque
from datetime import datetime, timezone
from hashlib import blake2s
import json
import os
from pathlib import Path
import re
import socket
import stat
import threading
import time

current = None
scope = threading.local()
_LIMIT = 120_000
_SECRET = re.compile(
    r"(?i)-----BEGIN [^-]*PRIVATE KEY|(?:authorization|bearer|password|passwd|api[-_ ]?key|"
    r"access[-_ ]?token|secret|session[-_ ]?token|cookie|client[-_ ]?secret)[\"'\\\s:=]+[^\s]{3,}|"
    r"\btoken[\x22\x27\\\s]*[:=]|\b(?:sk-|gh[pousr]_|github_pat_|AKIA|xox[baprs]-)[\w-]{6,}|"
    r"\beyJ[\w-]+\.[\w-]+\.[\w-]+|://[^/\s]+:[^/\s]+@")
_TOOLS = frozenset("read_file write_file edit_file delete_file list_files search_files "
                   "run_command calculate query_csv verify_change".split())


def tool(name):
    return name if isinstance(name, str) and name in _TOOLS else "unknown"


def tag(value):
    """Opaque correlation only within this run. No persistent fingerprint of user content."""
    tap = current
    if tap and value:
        try:
            return blake2s(str(value).encode("utf8", "replace"), key=tap.key, digest_size=10).hexdigest()
        except Exception:
            tap.drops += 1


def now():
    return time.monotonic_ns()


def _private(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError("unsafe monitor directory")


class Tap:
    def __init__(self, mode):
        home = Path.home()/".tarsier"
        _private(home)
        _private(home/"run")
        self.session = os.urandom(8).hex()
        self.key = os.urandom(16)
        self.path = home/"run"/f"{os.getpid()}-{self.session}.sock"
        self.mode = mode
        self.lock = threading.Lock()
        self.queue = deque()
        self.history = deque(maxlen=128)
        self.wake = threading.Event()
        self.connected = self.closing = False
        self.sequence = self.turn = self.drops = self.high = 0
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.worker = threading.Thread(target=self.serve, name="raven-events", daemon=True)
        try:
            self.listener.bind(str(self.path))
            self.path.chmod(0o600)
            self.listener.listen(2)
            self.listener.setblocking(False)
            self.worker.start()
        except Exception:
            self.listener.close()
            self.path.unlink(missing_ok=True)
            raise

    def publish(self, item, private):
        with self.lock:
            self.sequence += 1
            item.update(sequence=self.sequence, event_id=f"{self.session}.{self.sequence}",
                        drops=self.drops, depth=len(self.queue))
            if len(self.queue) >= (224 if item["level"] == "DEBUG" else 256):
                self.drops += 1
                return
            self.queue.append((item, private if self.connected else None))
            self.high = max(self.high, len(self.queue))
        self.wake.set()

    def serve(self):
        client = None
        pending = bytearray()
        deadline = None
        try:
            while True:
                self.wake.clear()
                if client is None:
                    try:
                        client, _ = self.listener.accept()
                        client.setblocking(False)
                        pending = bytearray(b"".join(self.history))
                        self.connected = True
                    except BlockingIOError:
                        pass
                with self.lock:
                    batch = list(self.queue)
                    self.queue.clear()
                for item, private in batch:
                    try:
                        meta = json.dumps(item, separators=(",", ":"), allow_nan=False).encode()
                        if len(meta) > 16000:
                            self.drops += 1
                            continue
                        self.history.append(meta + b"\n")
                        if client is not None:
                            if private and self.mode in ("trace", "neural"):
                                meta = meta[:-1] + b',"private":' + private + b"}"
                            pending.extend(meta + b"\n")
                    except Exception:
                        self.drops += 1
                if client is not None:
                    try:
                        if len(pending) > 2_500_000:
                            self.drops += 1
                            raise OSError("slow consumer")
                        if pending:
                            del pending[:client.send(pending)]
                        else:
                            client.recv(1)
                            raise OSError("one-way only")
                    except BlockingIOError:
                        pass
                    except OSError:
                        client.close()
                        client = None
                        self.connected = False
                        pending.clear()
                if self.closing and not self.queue:
                    deadline = deadline or time.monotonic() + .12
                    if not pending or time.monotonic() >= deadline:
                        break
                self.wake.wait(.025 if client is None or pending else .1)
        finally:
            if client is not None:
                client.close()
            self.connected = False
            self.listener.close()
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


def emit(event, origin="raven", *, level="INFO", status="", since=None, private=None, **data):
    tap = current
    if tap is None:
        return
    try:
        ns = now()
        redacted = truncated = False
        raw = None
        if private and tap.connected and tap.mode in ("trace", "neural"):
            text = json.dumps(private, ensure_ascii=True, separators=(",", ":"))
            if len(text) > _LIMIT:
                truncated = True
            elif _SECRET.search(text):
                redacted = True
            else:
                raw = text.encode()
        tap.publish(dict(schema_version=1, session_id=tap.session, turn_id=getattr(scope, "turn", 0),
                         request_id=getattr(scope, "request", 0), operation_id=getattr(scope, "operation", 0),
                         timestamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                         monotonic_ns=ns, duration_ms=round((ns-since)/1e6, 3) if since else None,
                         origin=origin, event=event, level=level, status=status, data=data,
                         provenance="OBSERVED", capture=tap.mode, redacted=redacted, truncated=truncated,
                         availability="metadata" if not raw else "attached_only"), raw)
    except Exception:
        tap.drops += 1


def start(mode="metadata"):
    global current
    if current or mode not in ("metadata", "trace", "neural") or os.name != "posix":
        return
    try:
        current = Tap(mode)
        emit("session_started", pid=os.getpid())
    except Exception:
        current = None


def stop():
    global current
    tap = current
    if tap:
        emit("session_ended", high_water=tap.high)
        current = None
        tap.closing = True
        tap.wake.set()
        try:
            tap.worker.join(.2)
        except RuntimeError:
            pass


def command(text):
    arg = text.lower().strip().split()[1:]
    if arg == ["off"]:
        stop()
    elif arg in (["on"], ["trace", "off"], ["neural", "off"]):
        if current and current.mode != "metadata":
            stop()
        start()
    elif arg in (["trace", "on"], ["neural", "on"]):
        start()
        if current:
            current.mode = arg[0]
            emit("capture_changed", level="WARNING")
    elif arg not in ([], ["status"]):
        return "/debug on | off | status | trace on/off | neural on/off"
    if not current:
        return "Tarsier OFF or unavailable"
    notice = " SENSITIVE: prompts, outputs and tool data visible locally." if current.mode != "metadata" else ""
    return (f"Tarsier {current.mode.upper()} {current.session} connected={current.connected} "
            f"dropped={current.drops}.{notice}")
