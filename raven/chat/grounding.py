"""Keep runtime-looking markers out of model prose except in explicit examples."""
import re

MARKER = re.compile(r"(?im)^\s*\[Workspace actions:.*")


def fabricated_marker(prompt, text):
    return bool(MARKER.search(text) and not re.match(
        r"(?i)^(?:explain|quote|translate|copy|jelaskan|salin|terjemahkan)\b", prompt))


class SafeStream:
    """Hold bracketed tails until the model/runtime marker check completes."""

    def __init__(self, send):
        self.send = send
        self.pending = []
        self.blocked = False

    def __call__(self, chunk):
        if self.pending or "[" in chunk:
            self.pending.append(chunk)
            if self.blocked:
                return
            # A list, code index or link can resume streaming immediately.
            candidate = "".join(self.pending)
            prefix = "[workspace actions:"
            self.blocked = bool(MARKER.search(candidate))
            if self.blocked or prefix.startswith("[" + candidate.rpartition("[")[2].lower()):
                return
            self.pending.clear()
            chunk = candidate
        self.send(chunk)

    def finish(self, rejected, text):
        if rejected:
            self.send(text)
        elif self.pending:
            self.send("".join(self.pending))
