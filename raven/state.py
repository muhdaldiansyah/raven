"""One private local journal for versioned facts and resumable pure requests."""

from contextlib import suppress
import fcntl
import os
import secrets
import stat
import time

from .contracts import RavenError, decode, encode, fields, identifier, integer, invalid, text

_STORE_BYTES = 1_048_576
_MAX_REVISION = 2**53 - 1
_STATE = "state.json"


def _private_file(fd: int) -> None:
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        raise RavenError("denied", "The state files must be private regular files without hard links")


class Journal:
    """Keep a local lock for the lifetime of a composed state operation."""

    def __init__(self, directory: str):
        self.directory = text(directory, "State directory", 4096).rstrip("/") or "/"
        if not os.path.isabs(directory):
            raise invalid("Use an absolute private state-directory path")
        self.fd = self.lock = None

    def __enter__(self):
        if self.fd is not None:
            raise RavenError("conflict", "The journal is already open")
        try:
            with suppress(FileExistsError):
                os.mkdir(self.directory, 0o700)
            self.fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            info = os.fstat(self.fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise RavenError("denied", "The state directory must be private and owned by the caller")
            self.lock = os.open("lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                                0o600, dir_fd=self.fd)
            _private_file(self.lock)
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RavenError("conflict", "The journal already has an active operation") from error
            self.data = self._load()
            return self
        except BaseException as error:
            self.__exit__()
            if isinstance(error, OSError):
                raise RavenError("io", "The private journal could not be opened") from error
            raise

    def __exit__(self, *_):
        for fd in (self.lock, self.fd):
            if fd is not None:
                os.close(fd)
        self.lock = self.fd = None

    def _load(self) -> dict:
        try:
            fd = os.open(_STATE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=self.fd)
        except FileNotFoundError:
            return {"format": 1, "revision": 0, "facts": {}, "jobs": {}}
        with os.fdopen(fd, "rb") as stream:
            _private_file(stream.fileno())
            wire = stream.read(_STORE_BYTES + 1)
        try:
            if len(wire) > _STORE_BYTES:
                raise invalid("State exceeds its size bound")
            data = fields(decode(wire), {"format", "revision", "facts", "jobs"})
            revision = integer(data["revision"], "State revision", 0, _MAX_REVISION)
            if (type(data["format"]) is not int or data["format"] != 1
                    or not isinstance(data["facts"], dict) or len(data["facts"]) > 32
                    or not isinstance(data["jobs"], dict) or len(data["jobs"]) > 64):
                raise invalid("Unknown state format or bounds")
            for key, record in data["facts"].items():
                identifier(key, "Fact key")
                fields(record, {"value", "revision"})
                text(record["value"], "Fact", 512, empty=True)
                integer(record["revision"], "Fact revision", 1, revision)
            return data
        except RavenError as error:
            raise RavenError("invalid_state", "The journal does not match Raven's state format") from error

    def save(self) -> None:
        raw = encode(self.data).encode("utf-8")
        if len(raw) > _STORE_BYTES:
            raise RavenError("budget", "The journal is full. Use a new private state directory.")
        temporary = ".state-" + secrets.token_hex(16)
        try:
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600,
                         dir_fd=self.fd)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, _STATE, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                os.fsync(self.fd)
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(temporary, dir_fd=self.fd)
        except OSError as error:
            raise RavenError("io", "The state checkpoint could not be confirmed") from error

    @property
    def facts(self) -> dict:
        return self.data["facts"]

    def correct(self, key: str, value: str, previous: int) -> dict:
        identifier(key, "Fact key")
        text(value, "Fact", 512, empty=True)
        integer(previous, "Previous revision", 0, _MAX_REVISION)
        current = self.facts.get(key)
        if previous != (current["revision"] if current else 0):
            raise RavenError("conflict", "The fact revision changed")
        if not current and len(self.facts) >= 32:
            raise RavenError("budget", "The journal already contains 32 facts")
        revision = integer(self.data["revision"] + 1, "Next revision", 1, _MAX_REVISION)
        result = {"value": value, "revision": revision}
        self.data["revision"] = revision
        self.facts[key] = result
        self.save()
        return result

    def forget(self, key: str) -> bool:
        identifier(key, "Fact key")
        if key not in self.facts:
            return False
        self.data["revision"] = integer(self.data["revision"] + 1, "Next revision", 1, _MAX_REVISION)
        del self.facts[key]
        self.save()
        return True

    def _job(self, request_id: str) -> dict | None:
        identifier(request_id, "Request ID")
        if request_id not in self.data["jobs"]:
            return None
        job = self.data["jobs"][request_id]
        try:
            fields(job, {"binding", "revision", "expires", "progress", "result", "delivery", "acknowledged"})
            integer(job["revision"], "Request revision", 0, self.data["revision"])
            if (not isinstance(job["binding"], str) or len(job["binding"]) != 64
                    or type(job["expires"]) not in (int, float) or not 0 < job["expires"] < 10**12
                    or not isinstance(job["progress"], dict) or type(job["acknowledged"]) is not bool):
                raise invalid("Unknown checkpoint fields")
            if job["result"] is None:
                if job["delivery"] is not None or job["acknowledged"]:
                    raise invalid("A pending request cannot be acknowledged")
            elif (not isinstance(job["delivery"], str) or len(job["delivery"]) != 32
                  or not isinstance(job["result"], dict)):
                raise invalid("The terminal checkpoint is malformed")
        except RavenError as error:
            raise RavenError("invalid_state", "The requested checkpoint is malformed") from error
        return job

    def begin(self, request_id: str, binding: str, seconds: float, progress: dict) -> dict:
        job = self._job(request_id)
        revision = self.data["revision"]
        if job is not None:
            if job["binding"] != binding:
                raise RavenError("conflict", "The request ID is bound to different input or authority")
            if job["revision"] == revision:
                return job
        elif len(self.data["jobs"]) >= 64:
            raise RavenError("budget", "The journal already contains 64 request IDs")
        job = {"binding": binding, "revision": revision, "expires": time.time() + seconds,
               "progress": progress, "result": None, "delivery": None, "acknowledged": False}
        self.data["jobs"][request_id] = job
        self.save()
        return job

    def finish(self, job: dict, result: dict) -> dict:
        job["delivery"] = secrets.token_hex(16)
        job["result"] = result | {"delivery": job["delivery"]}
        job["progress"] = {}
        self.save()
        return job["result"]

    def ack(self, request_id: str, delivery: str) -> None:
        text(delivery, "Delivery token", 32)
        job = self._job(request_id)
        if (job is None or job["revision"] != self.data["revision"] or job["delivery"] != delivery
                or job["result"].get("delivery") != delivery):
            raise RavenError("conflict", "This delivery is unavailable or superseded")
        if not job["acknowledged"]:
            job["acknowledged"] = True
            self.save()
