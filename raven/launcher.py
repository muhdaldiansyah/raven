"""Select local assets and own one managed inference process."""

from contextlib import contextmanager, suppress
import ctypes
import fcntl
import os
from pathlib import Path
import platform
import secrets
import signal
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryFile
import time

from .contracts import RavenError, decode, encode, fields, integer, text
from .model import DEFAULT_MODEL, LocalModel

_ROOT = Path(__file__).resolve().parent.parent
_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60
_STOP_SECONDS = 4
_KILL_SECONDS = 2
_POLL_SECONDS = 0.05
_RECORD_BYTES = 16_384
_KAPITSA = Path("bin/kapitsa/kapitsa")
_MLX_HOME = Path("models/kapitsa")
_RUNTIME_LOCK = "runtime.lock"
_SERVER_LOCK = "server.lock"
_SERVER_RECORD = "server.json"
_DARWIN_LIB = None


class _ProcBsdInfo(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint32), ("status", ctypes.c_uint32), ("xstatus", ctypes.c_uint32),
        ("pid", ctypes.c_uint32), ("ppid", ctypes.c_uint32), ("uid", ctypes.c_uint32),
        ("gid", ctypes.c_uint32), ("ruid", ctypes.c_uint32), ("rgid", ctypes.c_uint32),
        ("svuid", ctypes.c_uint32), ("svgid", ctypes.c_uint32), ("rfu", ctypes.c_uint32),
        ("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32), ("nfiles", ctypes.c_uint32),
        ("pgid", ctypes.c_uint32), ("pjobc", ctypes.c_uint32), ("tdev", ctypes.c_uint32),
        ("tpgid", ctypes.c_uint32), ("nice", ctypes.c_int32),
        ("start_sec", ctypes.c_uint64), ("start_usec", ctypes.c_uint64),
    ]


def _darwin_libc():
    global _DARWIN_LIB
    if _DARWIN_LIB is None:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                               ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        _DARWIN_LIB = lib
    return _DARWIN_LIB


def _inspect_darwin(pid: int) -> dict | None:
    try:
        lib = _darwin_libc()
        info = _ProcBsdInfo()
        if lib.proc_pidinfo(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info)) != ctypes.sizeof(info):
            return None
        path_buf = ctypes.create_string_buffer(4096)
        if lib.proc_pidpath(pid, path_buf, len(path_buf)) <= 0:
            return None
        mib, size = (ctypes.c_int * 3)(1, 49, pid), ctypes.c_size_t(0)
        if lib.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0 or size.value < 4:
            return None
        size = ctypes.c_size_t(size.value + 1024)
        raw = ctypes.create_string_buffer(size.value)
        if lib.sysctl(mib, 3, raw, ctypes.byref(size), None, 0) != 0 or size.value < 4:
            return None
        data = raw.raw[:size.value]
        argc, pos = int.from_bytes(data[:4], "little"), data.index(b"\0", 4)
        while pos < len(data) and data[pos] == 0:
            pos += 1
        argv = []
        for _ in range(argc):
            end = data.index(b"\0", pos)
            argv.append(data[pos:end].decode("utf-8", errors="surrogateescape"))
            pos = end + 1
        return {"pid": int(info.pid), "pgid": int(info.pgid), "uid": int(info.uid),
                "start_time": f"{info.start_sec}.{info.start_usec:06d}",
                "exe": path_buf.value.decode("utf-8", errors="surrogateescape"), "argv": tuple(argv)}
    except (OSError, ValueError):
        return None


def _inspect_linux(pid: int) -> dict | None:
    proc = Path(f"/proc/{pid}")
    try:
        uid = proc.stat().st_uid
        stat_text = (proc / "stat").read_text("utf-8", errors="replace")
        tail = stat_text[stat_text.rfind(")") + 2:].split()
        if len(tail) <= 19:
            return None
        raw_cmd = (proc / "cmdline").read_bytes()
        argv = tuple(part.decode("utf-8", errors="surrogateescape")
                     for part in raw_cmd.rstrip(b"\0").split(b"\0")) if raw_cmd else ()
        return {"pid": pid, "pgid": int(tail[2]), "uid": uid, "start_time": tail[19],
                "exe": os.readlink(proc / "exe"), "argv": argv}
    except (OSError, ValueError):
        return None


def _inspect_process(pid: int) -> dict | None:
    if type(pid) is not int or pid < 2:
        return None
    if sys.platform == "darwin":
        return _inspect_darwin(pid)
    return _inspect_linux(pid) if sys.platform.startswith("linux") else None


def _apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def _engine(value: str | None, gguf: Path | None, server: Path | None) -> str:
    if value is not None:
        return value
    if gguf is None and server is None and _apple_silicon() and (_ROOT / _KAPITSA).exists():
        return "kapitsa"
    return "llama"


def _local(path: Path) -> Path:
    resolved = (_ROOT / path).resolve()
    if not resolved.is_relative_to(_ROOT):
        raise RavenError("runtime", f"Workspace asset points outside Raven ({path})")
    return resolved


def _configuration(engine: str, gguf: Path | None, server: Path | None,
                   port: int, alias: str) -> tuple[list[str], dict[str, str], str, str]:
    if engine == "kapitsa":
        if not _apple_silicon():
            raise RavenError("runtime", "Kapitsa requires macOS on Apple Silicon")
        executable = _local(_KAPITSA)
        home = _local(_MLX_HOME)
        pack = home / "models" / "qwen3.5-4b-4bit"
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
                     "model.safetensors", "mtp.safetensors", "dflash2/config.json", "dflash2/model.safetensors"):
            asset = _local(pack / name)
            if not asset.is_file() or not os.access(asset, os.R_OK):
                raise RavenError("runtime", f"Missing Kapitsa model asset ({name})")
        args = ["serve", "--model", str(pack), "--model-id", alias, "--private", "--port", str(port),
                "--context", "8192", "--slots", "2", "--disk-cache", "4G", "--dflash", "auto",
                "--profile", "precise", "--idle-unload", "0"]
        env = {"HOME": str(Path.home()), "PATH": "/usr/bin:/bin", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
               "KAPITSA_HOME": str(home), "KAPITSA_NO_AUTO_UPDATE": "1"}
        label, provider = DEFAULT_MODEL, "Kapitsa"
    else:
        executable = _local(Path("bin/llama-server")) if server is None else server.expanduser().resolve()
        if gguf is None:
            candidates = [path for path in _local(Path("models")).glob("*")
                          if path.suffix.lower() == ".gguf" and path.is_file()]
            if len(candidates) != 1:
                raise RavenError("runtime", "Place one GGUF file in models/ or choose one with --gguf PATH")
            weights = _local(candidates[0])
        else:
            weights = gguf.expanduser().resolve()
        if weights.suffix.lower() != ".gguf" or not weights.is_file():
            raise RavenError("runtime", f"The GGUF file is unavailable ({weights})")
        args = ["-m", str(weights), "--host", _HOST, "--port", str(port), "--alias", alias,
                "--parallel", "1", "--ctx-size", "8192", "--jinja", "--offline", "--no-context-shift",
                "--reasoning", "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui"]
        env = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
        label, provider = weights.stem, "llama.cpp"
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError("runtime", f"The {provider} executable is unavailable ({executable})")
    return [str(executable), *args], env, label, provider


def _open_private(path: Path, flags: int, *, tighten: bool = False) -> int:
    fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise RavenError("runtime", f"Lifecycle file must be a private regular file ({path.name})")
        if info.st_mode & 0o077:
            if not tighten:
                raise RavenError("runtime", f"Lifecycle file must be private ({path.name})")
            os.fchmod(fd, 0o600)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _try_lock(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _unlink_record(path: Path) -> None:
    with suppress(OSError):
        os.unlink(path)


def _write_record(private: Path, record: dict) -> None:
    temp = private / f".{_SERVER_RECORD}.{os.getpid()}.{secrets.token_hex(4)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encode(record).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, private / _SERVER_RECORD)
    except BaseException:
        _unlink_record(temp)
        raise


def _read_record(path: Path) -> dict | None:
    try:
        with os.fdopen(_open_private(path, os.O_RDONLY), "rb") as stream:
            raw = stream.read(_RECORD_BYTES + 1)
    except (OSError, RavenError):
        return None
    if not raw or len(raw) > _RECORD_BYTES:
        return None
    try:
        data = fields(decode(raw), {"pid", "pgid", "uid", "start_time", "exe", "engine", "port", "alias"})
        pid = integer(data["pid"], "Server PID", 2, 2**31 - 1)
        record = {
            "pid": pid, "pgid": integer(data["pgid"], "Server PGID", 2, 2**31 - 1),
            "uid": integer(data["uid"], "Server UID", 0, 2**31 - 1),
            "port": integer(data["port"], "Server port", 1, 65535),
            "start_time": text(data["start_time"], "Server start time", 64),
            "exe": text(data["exe"], "Server executable", 4096),
            "alias": text(data["alias"], "Server alias", 160), "engine": data["engine"],
        }
    except RavenError:
        return None
    if (record["pgid"] != pid or record["engine"] not in ("kapitsa", "llama")
            or not os.path.isabs(record["exe"]) or not record["alias"].startswith("raven-")):
        return None
    return record


def _matches_owner(record: dict, info: dict | None) -> bool:
    return (info is not None and info["pid"] == record["pid"] and info["pgid"] == record["pgid"] == info["pid"]
            and info["uid"] == record["uid"] == os.getuid() and info["start_time"] == record["start_time"]
            and info["exe"] == record["exe"] and record["alias"] in info["argv"] and str(record["port"]) in info["argv"])


def _wait_lock(fd: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not _try_lock(fd):
        if (left := deadline - time.monotonic()) <= 0:
            return False
        time.sleep(min(_POLL_SECONDS, left))
    return True


def _signal_process(pid: int, sig: int, pidfd: int | None) -> None:
    if pidfd is not None:
        signal.pidfd_send_signal(pidfd, sig)
    else:
        os.kill(pid, sig)


def _recover_orphan(server_fd: int, record_path: Path) -> None:
    def fail(reason: str) -> None:
        if _try_lock(server_fd):
            _unlink_record(record_path)
            return
        raise RavenError("conflict", f"{reason} Stop the orphaned server manually before starting Raven.")

    record = _read_record(record_path)
    if record is None:
        return fail("An orphaned Raven model server holds .raven/server.lock without a valid ownership record.")
    pid, pidfd = record["pid"], None
    if hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"):
        try:
            pidfd = os.pidfd_open(pid)
        except ProcessLookupError:
            if _wait_lock(server_fd, 0.5):
                _unlink_record(record_path)
                return
            return fail(f"An orphaned Raven model server holds .raven/server.lock after PID {pid} exited.")
        except OSError:
            pidfd = None
    try:
        if not _matches_owner(record, _inspect_process(pid)):
            return fail(f"An orphaned Raven model server holds .raven/server.lock, but PID {pid} failed verification.")
        if _try_lock(server_fd):
            _unlink_record(record_path)
            return
        for sig, wait_s in ((signal.SIGTERM, _STOP_SECONDS), (signal.SIGKILL, _KILL_SECONDS)):
            if sig == signal.SIGKILL:
                if _try_lock(server_fd):
                    _unlink_record(record_path)
                    return
                if pidfd is None and not _matches_owner(record, _inspect_process(pid)):
                    break
            try:
                _signal_process(pid, sig, pidfd)
            except ProcessLookupError:
                if _wait_lock(server_fd, 0.5):
                    _unlink_record(record_path)
                    return
                break
            except OSError as error:
                raise RavenError("conflict", f"Could not signal orphaned Raven model server (PID {pid}). "
                                 "Stop it manually before starting Raven.") from error
            if _wait_lock(server_fd, wait_s):
                _unlink_record(record_path)
                return
        fail(f"Orphaned Raven model server (PID {pid}) did not release .raven/server.lock.")
    finally:
        if pidfd is not None:
            os.close(pidfd)


def _acquire_server_lock(private: Path) -> int:
    server_fd = _open_private(private / _SERVER_LOCK, os.O_CREAT | os.O_RDWR, tighten=True)
    record_path = private / _SERVER_RECORD
    try:
        if _try_lock(server_fd):
            _unlink_record(record_path)
        else:
            _recover_orphan(server_fd, record_path)
        return server_fd
    except BaseException:
        os.close(server_fd)
        raise


def _wait_ready(child: subprocess.Popen, model: LocalModel) -> None:
    deadline = time.monotonic() + _STARTUP_SECONDS
    while (left := deadline - time.monotonic()) > 0:
        if (code := child.poll()) is not None:
            raise RavenError("runtime", f"The model server exited with code {code} before it was ready")
        try:
            model.verify(min(0.5, left), require_health=True)
        except RavenError as error:
            if error.code not in ("unavailable", "timeout"):
                raise
        else:
            if child.poll() is None:
                return
        time.sleep(0.1)
    raise RavenError("timeout", f"The model did not become ready within {_STARTUP_SECONDS} seconds")


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except BaseException:
        child.kill()
        child.wait()
        raise


def _publish_record(private: Path, child: subprocess.Popen, engine: str, port: int, alias: str) -> None:
    info = _inspect_process(child.pid)
    if info is not None and child.poll() is None:
        _write_record(private, {"pid": info["pid"], "pgid": info["pgid"], "uid": info["uid"],
                                "start_time": info["start_time"], "exe": info["exe"],
                                "engine": engine, "port": port, "alias": alias})


@contextmanager
def managed(engine: str | None, gguf: Path | None = None, server: Path | None = None):
    engine = _engine(engine, gguf, server)
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        port = probe.getsockname()[1]
    # A server already on the chosen port cannot satisfy this session's identity check.
    alias = "raven-" + secrets.token_hex(12)
    command, env, label, provider = _configuration(engine, gguf, server, port, alias)
    private = _local(Path(".raven"))
    private.mkdir(mode=0o700, exist_ok=True)
    record_path = private / _SERVER_RECORD
    lock_fd = _open_private(private / _RUNTIME_LOCK, os.O_CREAT | os.O_RDWR, tighten=True)
    with os.fdopen(lock_fd, "r+b") as lock, TemporaryFile() as log:
        if not _try_lock(lock.fileno()):
            raise RavenError("conflict", "This workspace already has a managed model server")
        server_fd = _acquire_server_lock(private)
        print(f"Loading {provider}...", file=sys.stderr, flush=True)
        try:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     env=env, start_new_session=True, pass_fds=(server_fd,))
        finally:
            os.close(server_fd)
        try:
            _publish_record(private, child, engine, port, alias)
            model = LocalModel(f"http://{_HOST}:{port}/v1/chat/completions", alias, exited=child.poll)
            try:
                _wait_ready(child, model)
            except RavenError as error:
                offset = max(0, os.fstat(log.fileno()).st_size - 4096)
                detail = os.pread(log.fileno(), 4096, offset).decode("utf-8", errors="replace").strip()
                if detail:
                    raise RavenError(error.code, f"{error}\n{detail}") from error
                raise
            _publish_record(private, child, engine, port, alias)
            yield model, label, provider
        finally:
            try:
                _stop(child)
            finally:
                if child.poll() is not None:
                    _unlink_record(record_path)
