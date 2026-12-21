"""One-way socket and bounded recordings. No dependencies on Raven or MLX."""

import json
import os
import re
import socket
import stat
from collections import deque
from pathlib import Path

ROOT = Path.home() / ".tarsier"
LIMIT = 140000
SESSION = re.compile("[0-9a-f]{16}")
SOCKET = re.compile(r"(\d+)-([0-9a-f]{16})\.sock")
MAX_LOG = 10 * 1024 * 1024


def check(path, kind):
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("unsafe path or permissions under ~/.tarsier")
    return info


def directory(name, create=False):
    path = ROOT / name
    for entry in (ROOT, path):
        if create:
            entry.mkdir(mode=0o700, exist_ok=True)
        check(entry, stat.S_ISDIR)
    return path


def sockets():
    try:
        for path in sorted(
            directory("run").glob("*.sock"),
            key=lambda p: p.lstat().st_mtime,
            reverse=True,
        ):
            m = SOCKET.fullmatch(path.name)
            if m:
                try:
                    check(path, stat.S_ISSOCK)
                    if not 0 < int(m[1]) <= 2147483647:
                        continue
                    os.kill(int(m[1]), 0)
                except (OSError, OverflowError, ValueError):
                    continue
                yield m[2], path
    except FileNotFoundError:
        return


def decode(raw, session):
    if len(raw) > LIMIT or not raw.endswith(b"\n"):
        raise ValueError("partial or oversized frame")
    row = json.loads(raw)
    if (
        not isinstance(row, dict)
        or row.get("schema_version") != 1
        or row.get("session_id") != session
        or not isinstance(row.get("data"), dict)
        or row.get("event_id") != f"{session}.{row.get('sequence')}"
        or (
            row.get("duration_ms") is not None
            and (
                type(row["duration_ms"]) not in (float, int)
                or not 0 <= row["duration_ms"] < 1e12
            )
        )
        or not isinstance(row.get("private", {}), dict)
        or not all(
            type(row.get(k)) is int and row[k] >= 0
            for k in (
                "turn_id",
                "sequence",
                "monotonic_ns",
                "operation_id",
                "request_id",
                "drops",
            )
        )
        or not all(
            isinstance(row.get(k), str)
            for k in ("event", "event_id", "level", "origin", "timestamp", "status")
        )
    ):
        raise ValueError("malformed or incompatible v1 frame")
    return row


def read(stream, session):
    while raw := stream.readline(LIMIT + 1):
        try:
            yield decode(raw, session)
        except (ValueError, RecursionError):
            yield None
            if len(raw) > LIMIT:
                break


def attach(path, session):
    check(path, stat.S_ISSOCK)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        sock.connect(str(path))
        sock.settimeout(None)
        with sock.makefile("rb") as stream:
            yield from read(stream, session)


def recordings():
    try:
        for path in directory("sessions").glob("*.jsonl"):
            if SESSION.fullmatch(path.stem):
                check(path, stat.S_ISREG)
                yield path.stem
    except FileNotFoundError:
        return


def log_path(session, create=False):
    if not SESSION.fullmatch(session):
        raise ValueError("invalid session id")
    return directory("sessions", create) / (session + ".jsonl")


def offline(session):
    path = log_path(session)
    for part in (path.with_suffix(".2"), path.with_suffix(".1"), path):
        try:
            check(part, stat.S_ISREG)
        except FileNotFoundError:
            if part == path:
                raise
            continue
        with part.open("rb") as stream:
            yield from read(stream, session)


class Recorder:
    def __init__(self, session, sensitive=False, max_bytes=None):
        self.limit = max_bytes or MAX_LOG
        self.path = log_path(session, True)
        self.sensitive = sensitive
        self.last = 0
        if self.path.exists():
            check(self.path, stat.S_ISREG)
            with self.path.open("rb") as file:
                end = deque(file, maxlen=1)
                if end:
                    self.last = decode(end[0], session)["sequence"]

    def write(self, row):
        if row["sequence"] <= self.last:
            return
        if not self.sensitive:
            row = {k: v for k, v in row.items() if k != "private"}
        raw = (json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if (
            self.path.exists()
            and check(self.path, stat.S_ISREG).st_size + len(raw) > self.limit
        ):
            older = self.path.with_suffix(".1")
            if older.exists():
                check(older, stat.S_ISREG)
                older.replace(self.path.with_suffix(".2"))
            self.path.replace(older)
        flags = os.O_APPEND | os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(self.path, flags, 0o600), "ab") as stream:
            info = os.fstat(stream.fileno())
            if (
                info.st_nlink != 1
                or not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o077
            ):
                raise ValueError("unsafe recording")
            stream.write(raw)
        self.last = row["sequence"]
