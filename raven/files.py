"""Explicit file grants, descriptor-relative I/O, and witnessed effects."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
import errno
from hashlib import sha256
import os
import secrets
import stat

from .contracts import RavenError, decode, fields, invalid, text
from .model import ToolCall

_READ_BYTES = 8192
_WRITE_BYTES = 16_384
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW


def relative(value: str) -> tuple[str, ...]:
    path = text(value, "Relative path", 1024)
    parts = tuple(path.split("/"))
    if len(parts) > 24 or any(part in {"", ".", ".."} for part in parts) or "\\" in path:
        raise RavenError("denied", "A file path must stay beneath its authorized root")
    return parts


@dataclass(frozen=True)
class Artifact:
    path: str
    exact: str

    def __post_init__(self):
        relative(self.path)
        text(self.exact, "Authorized artifact", _WRITE_BYTES, empty=True)


@dataclass(frozen=True)
class Scope:
    root: str
    read: tuple[str, ...] = ()
    write: Artifact | None = None

    def __post_init__(self):
        text(self.root, "Root directory", 4096)
        if not os.path.isabs(self.root) or not isinstance(self.read, tuple) or len(self.read) > 16:
            raise invalid("Use an absolute root directory and up to 16 explicit read paths")
        for path in self.read:
            relative(path)
        if len(set(self.read)) != len(self.read) or (self.write is not None and not isinstance(self.write, Artifact)):
            raise invalid("Read paths must be unique and a write needs an exact artifact contract")
        if not self.read and self.write is None:
            raise invalid("A file scope needs an explicit read or write grant")

    def tools(self) -> list[dict]:
        specs = []
        if self.read:
            specs.append(_tool("read_text", "Read a granted UTF-8 file relative to the authorized root.", {
                "path": {"type": "string", "enum": list(self.read)},
            }))
        if self.write:
            specs.append(_tool("write_text", "Create the exact approved artifact. Existing paths are protected.", {
                "path": {"type": "string", "enum": [self.write.path]},
                "text": {"type": "string", "description": "Exact caller-authorized UTF-8 content"},
            }))
        return specs


def _tool(name: str, description: str, arguments: dict) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": arguments,
        "required": list(arguments), "additionalProperties": False,
    }}}


def _io_error(error: OSError) -> RavenError:
    if error.errno in (errno.EACCES, errno.EPERM, errno.ELOOP, errno.ENOTDIR, errno.EISDIR):
        return RavenError("denied", "The file location or type is outside the allowed scope")
    if error.errno == errno.ENOENT:
        return RavenError("not_found", "The scoped path does not exist")
    if error.errno == errno.EEXIST:
        return RavenError("conflict", "The authorized destination already exists")
    if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
        return RavenError("transient", "The scoped I/O was temporarily unavailable")
    return RavenError("io", "The scoped file operation failed")


@contextmanager
def open_root(scope: Scope):
    try:
        root = os.open(scope.root.rstrip("/") or "/", _DIR_FLAGS)
    except OSError as error:
        raise _io_error(error) from error
    try:
        yield root
    finally:
        os.close(root)


@contextmanager
def _parent(root: int, parts: tuple[str, ...]):
    fd = os.dup(root)
    try:
        for name in parts[:-1]:
            child = os.open(name, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, parts[-1]
    finally:
        os.close(fd)


def _read(parent: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RavenError("denied", "Only regular files without hard links can be read")
        if info.st_size > limit:
            raise RavenError("budget", "The scoped file exceeds its read limit")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise RavenError("budget", "The scoped file exceeds its read limit")
    return data


def _write(parent: int, name: str, content: bytes, check: Callable[[], float]) -> None:
    staging = ".raven-" + secrets.token_hex(16)
    fd = os.open(staging, _CREATE_FLAGS, 0o600, dir_fd=parent)
    publishing = False
    published = False
    try:
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            check()
            publishing = True
            os.link(staging, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            published = True
        finally:
            os.unlink(staging, dir_fd=parent)
        os.fsync(parent)
        if _read(parent, name, _WRITE_BYTES) != content:
            raise RavenError("unverified_effect", "The materialized artifact differs from the authorized bytes")
        check()
    except (OSError, RavenError, KeyboardInterrupt) as error:
        if published or (publishing and isinstance(error, KeyboardInterrupt)):
            raise RavenError("unverified_effect", "Artifact publication began and its effects could not be confirmed") from error
        raise


def dispatch(scope: Scope, root: int, call: ToolCall, *, begin: Callable[[], None],
             check: Callable[[], float], events: list[dict]) -> dict:
    """Authorize independently from tool visibility, then record physical attempts."""
    args = decode(text(call.arguments, "Tool arguments", 32_768))
    if call.name not in ("read_text", "write_text"):
        raise RavenError("denied", "The requested tool is outside the file scope")
    is_read = call.name == "read_text"
    fields(args, {"path"} if is_read else {"path", "text"})
    path = args["path"]
    parts = relative(path)
    if is_read:
        if path not in scope.read:
            raise RavenError("denied", "The requested file has no read grant")
    else:
        supplied = text(args["text"], "Proposed artifact", _WRITE_BYTES, empty=True)
        if scope.write is None or path != scope.write.path or supplied != scope.write.exact:
            raise RavenError("denied", "The proposed artifact differs from the explicit write grant")
    try:
        with _parent(root, parts) as (parent, name):
            for attempt in range(1, 3 if is_read else 2):
                begin()
                event = {"tool": call.name, "path": path, "attempt": attempt}
                try:
                    if is_read:
                        data = _read(parent, name, _READ_BYTES)
                        check()
                        content = text(data.decode("utf-8"), "File contents", _READ_BYTES, empty=True)
                    else:
                        data = supplied.encode("utf-8")
                        _write(parent, name, data, check)
                except KeyboardInterrupt:
                    events.append(event | {"status": "cancelled"})
                    raise
                except (OSError, RavenError, UnicodeError) as error:
                    if isinstance(error, OSError):
                        failure = _io_error(error)
                    elif isinstance(error, UnicodeError):
                        failure = invalid("The scoped file is not UTF-8 text")
                    else:
                        failure = error
                    events.append(event | {"status": failure.code})
                    if is_read and attempt == 1 and isinstance(error, OSError) and failure.code == "transient":
                        continue
                    if failure is error:
                        raise
                    raise failure from error
                facts = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
                events.append(event | {"status": "read" if is_read else "verified", **facts})
                return {"path": path, **facts, **({"text": content, "trust": "data"} if is_read else {})}
    except OSError as error:
        raise _io_error(error) from error
    raise AssertionError("file attempt did not settle")
