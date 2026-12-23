"""Raven's side of the audio worker, and the split of a streamed reply into spoken phrases."""
from contextlib import suppress
import json
import os
from pathlib import Path
import queue
import re
import subprocess
from tempfile import TemporaryFile
import threading
import time

from raven.errors import RavenError

WORKER, DUPLEX = (Path(__file__).with_name(name) for name in ("worker.py", "duplex.py"))
LOAD_SECONDS, LISTEN_SECONDS, STOP_SECONDS = 180, 60, 5


class Unusable(Exception):
    """Nothing to send. The worker stays available."""


class Quiet(Unusable):
    """Nobody spoke."""


class Speech:
    """One worker process. It ends when its stdin closes, so it cannot outlive Raven.

    Only listening waits. Replies are sent as they stream and play while Raven stays usable.
    A failure is kept in `problem` instead of raised, so it cannot discard the reply being generated.
    """

    def __init__(self, python: Path, models: Path, worker: Path | None = None, on_speech=None):
        """on_speech(self, number, heard) makes it full-duplex. It runs on the reader thread, with None on failure."""
        self.on_speech = on_speech
        self.duplex = on_speech is not None
        self.heard = 0  # the latest utterance Raven was told about
        self.forgets = 0  # how often typed input dropped what was being said
        self.held = None  # "tunggu": the reply waits for "lanjut". A new object for each time
        self.said = []  # phrases of this turn, to recognize Raven's own voice
        self.turn = 0
        self.problem = ""
        self.looping = False  # /listen: listen again after each spoken reply, until stopped
        self.open = False  # this turn has speech that is not confirmed as played
        self.phrases = Phrases()
        self.sending = threading.Lock()  # a reply streams on a worker thread while the terminal may silence it
        self.events = queue.Queue()
        self.log = TemporaryFile()
        self.process = subprocess.Popen(
            [str(python), "-I", "-B", str(worker or (DUPLEX if self.duplex else WORKER)), str(models)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.log, bufsize=0, process_group=0,  # Ctrl+C belongs to Raven
            env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
        self.reader = threading.Thread(target=self._read, name="raven-voice-events", daemon=True)
        try:
            os.set_blocking(self.process.stdin.fileno(), False)  # a stuck worker must not block a reply or a cancel
            self.reader.start()
        except BaseException:
            self.process.kill()
            self.process.wait()
            self.log.close()
            raise

    def _read(self):
        with suppress(ValueError, OSError):
            for line in self.process.stdout:
                kind, number, value = json.loads(line)
                if kind == "spoken":
                    self.on_speech(self, number, value)
                else:
                    self.events.put((kind, number, value))
        self.events.put(("failed", 0, ""))
        if self.duplex:
            self.on_speech(self, 0, None)

    def _send(self, kind: str, text: str = "", number: int | None = None) -> None:
        if self.problem:
            return
        line = (json.dumps([kind, self.turn if number is None else number, text]) + "\n").encode()
        try:
            with self.sending:
                written = self.process.stdin.write(line)
            if written != len(line):
                self.problem = "The audio worker is not responding."
        except (OSError, ValueError):
            self.problem = self._tail() or "The audio worker stopped."

    def _tail(self) -> str:
        with suppress(OSError, ValueError):  # closed meanwhile
            size = os.fstat(self.log.fileno()).st_size
            # The worker shares this file's position, so read without moving it.
            return os.pread(self.log.fileno(), 400, max(0, size - 400)).decode("utf-8", "replace").strip()
        return ""

    def _next(self, timeout: float | None):
        """Read one event. Return it only if it belongs to the current turn."""
        try:
            kind, turn, text = self.events.get(timeout=timeout) if timeout else self.events.get_nowait()
        except queue.Empty:
            return None
        if kind == "failed":
            self.problem = self.problem or text or self._tail() or "The audio worker stopped."
        elif turn == self.turn:
            self.open = self.open and kind != "played"
            return kind, text
        return ()

    def _wait(self, expected: str, seconds: float, cancel) -> str:
        deadline = time.monotonic() + seconds
        while not self.problem:
            if cancel is not None and cancel.is_set():
                raise KeyboardInterrupt
            if event := self._next(0.05):
                kind, text = event
                if kind == expected:
                    return text
                if expected == "heard" and kind in ("quiet", "unusable"):
                    raise (Quiet if kind == "quiet" else Unusable)(text)
            if time.monotonic() > deadline:
                self.problem = f"The audio worker did not respond in {seconds:.0f} seconds."
        raise RavenError(f"Audio failed. {self.problem}")

    def ready(self, cancel=None) -> None:
        self._wait("ready", LOAD_SECONDS, cancel)

    def listen(self, cancel=None) -> str:
        """Record one utterance. Its text is only ever sent as a message, never run as a command."""
        self.begin()
        try:
            self._send("listen")
            text = self._wait("heard", LISTEN_SECONDS, cancel)
        except KeyboardInterrupt:
            self._send("stop")
            try:  # the microphone is closed before the next message, or voice ends with the reason in `problem`
                self._wait("stopped", STOP_SECONDS, None)
            except RavenError:
                pass
            except KeyboardInterrupt:
                self.problem = self.problem or "It was interrupted before the microphone closed."
            raise
        return self.message(text)

    @staticmethod
    def message(text: str) -> str:
        """Recognized words as an ordinary message, or Unusable."""
        # "Raven, ..." typed is a request for a personal draft. Spoken, it is only a form of address.
        text = re.sub(r"^(\s*raven\s*,)+\s*", "", text, flags=re.IGNORECASE)
        if not text:
            raise Unusable("Only the name was heard. Say the question too.")
        if not text.isprintable() or text.lstrip().startswith("/"):
            raise Unusable("That was not usable as a message. Type commands instead.")
        return text

    def converse(self, cancel=None, on_status=lambda _status: None, on_problem=lambda _message: None) -> str:
        """The next utterance. /listen first lets the reply finish, then waits through silence."""
        try:
            while self.looping and self.open and not self.problem:
                on_status("Speaking...")
                self._next(0.05)
                if cancel is not None and cancel.is_set():
                    raise KeyboardInterrupt
            while True:
                on_status("Listening...")
                try:
                    return self.listen(cancel)
                except Unusable as error:
                    if not self.looping:
                        raise
                    if not isinstance(error, Quiet):
                        on_problem(f"{error} Listening again.")
        except KeyboardInterrupt:  # back to the prompt: later messages do not reopen the microphone
            self.looping = False
            self.hush()
            raise

    def begin(self) -> None:
        """Start a turn. Earlier speech stops."""
        self.hush()
        self.turn += 1
        self.phrases = Phrases()
        self.said = []

    def feed(self, text: str) -> None:
        self._say(self.phrases.feed(text))

    def end(self) -> None:
        self._say(self.phrases.feed("", final=True))
        if self.open:
            self._send("finish")

    def _say(self, phrases: list[str]) -> None:
        for phrase in phrases:
            self.open = True
            self.said.append(phrase)
            self._send("say", phrase)

    def speaking(self) -> bool:
        """True while something of the current turn is still playing or queued."""
        while self._next(None) is not None:
            pass
        return self.open

    def hush(self) -> bool:
        """Silence the current turn. True if there was something to silence."""
        if was_open := self.speaking():
            self._send("stop")
            self.open = False
        if self.held:
            self.release()
        return was_open

    def release(self) -> None:
        """Full-duplex: the latest utterance is dealt with, so playback may continue."""
        self.held = None
        self._send("release", number=self.heard)

    def typed(self) -> None:
        """The person uses the keyboard. That ends /listen, and in /duplex drops what is just being said."""
        self.looping = False
        if self.duplex:
            self.forgets += 1
            self._send("forget")

    def close(self) -> None:
        """The worker keeps no state, and the system releases its audio devices."""
        self.problem = self.problem or "Voice was closed."  # a reply may still be streaming into it
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.reader.join(1)
        if not self.reader.is_alive():
            self.process.stdout.close()
        self.log.close()


class Phrases:
    """Cut streamed text at sentences so speech starts early. Omit code blocks and Markdown marks."""

    LIMIT = 180
    FIRST_CLAUSE = 24  # only the first phrase may end at a comma, to reach audio sooner

    def __init__(self):
        self.pending, self.first = "", True
        self.in_code, self.ticks = False, 0

    def _visible(self, fragment: str) -> str:
        output = []
        for char in fragment:  # a fence can be split across fragments
            if char == "`":
                self.ticks += 1
                continue
            if self.ticks >= 3:
                self.in_code = not self.in_code
            self.ticks = 0
            if not self.in_code:
                output.append(char)
        return "".join(output)

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"https?://\S+", "", text)
        text = re.sub(r"[*#_~]", "", text)
        return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())

    def _cut(self, final: bool) -> int | None:
        """Where the next phrase ends. A mark counts only before whitespace, so 3.5 stays whole."""
        text = self.pending
        ends = [m.end() for m in re.finditer(r"[.!?;:](?=\s)|\n", text)
                if not re.fullmatch(r"\s*\d+\.", text[:m.end()])]  # "1." opens a list item
        if self.first and (comma := re.compile(r",(?=\s)").search(text, self.FIRST_CLAUSE - 1)):
            ends.append(comma.end())
        end = min(ends, default=None)
        if end is not None and end <= self.LIMIT:
            return end
        if len(text) >= self.LIMIT:
            space = text.rfind(" ", 0, self.LIMIT + 1)
            return space if space > 0 else self.LIMIT
        return len(text) if final and text else None

    def feed(self, fragment: str, final: bool = False) -> list[str]:
        self.pending += self._visible(fragment)
        phrases = []
        while (cut := self._cut(final)) is not None:
            phrase = self._clean(self.pending[:cut])
            self.pending = self.pending[cut:].lstrip()
            if any(c.isalnum() for c in phrase):
                phrases.append(phrase)
                self.first = False
        return phrases
