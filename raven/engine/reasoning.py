"""Bounds for Qwen3.5-4B Reasoning. Other modes keep the ordinary chat defaults."""
from raven.errors import RavenError


# Owned by the managed server's ExitStack, like control._KAPITSA.
ACTIVE: dict[int, str] = {}


def reserve(limit):
    # Keep room for a direct reply within the same ceiling, including small CLI limits.
    return min(384, (limit + 3) // 4)


class ThinkingStopped(RavenError):
    def __init__(self, tokens=None):
        super().__init__("Reasoning ended without an answer.")
        self.tokens = tokens


class RepetitionGuard:
    """Inspect only a rolling suffix of hidden tokens. Never log or replay it."""
    def __init__(self):
        self.tail = ""
        self.pending = 0

    def feed(self, text):
        self.tail = (self.tail + text)[-1536:]
        self.pending += len(text)
        if self.pending < 64 or len(self.tail) < 384:
            return
        self.pending = 0
        # Three adjacent identical passages, not just a repeated phrase or heading.
        for width in range(128, len(self.tail) // 3 + 1):
            part = self.tail[-width:]
            if self.tail.endswith(part * 3) and len(part.strip()) >= 96:
                raise ThinkingStopped()
