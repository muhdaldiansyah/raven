"""Bounded GGUF v3 metadata screening for recommended text models."""
import struct

from raven.chat.session import CONTEXT_SIZE
from raven.errors import RavenError

# Names present in pinned llama.cpp b13041. Special/experimental formats excluded.
ARCHITECTURES = frozenset(("llama", "gemma2", "gemma4", "qwen3", "qwen3moe",
                           "qwen35", "qwen35moe"))
MAX_METADATA = 128 * 1024**2
MAX_KEYS = 16384
MAX_ARRAY = 2_000_000
# GGUF primitive types: uint8,int8,uint16,int16,uint32,int32,float32,bool,
# string,array,uint64,int64,float64.
FORMATS = {0:"B", 1:"b", 2:"H", 3:"h", 4:"I", 5:"i", 6:"f", 7:"B",
           10:"Q", 11:"q", 12:"d"}


class Reader:
    def __init__(self, handle, size):
        self.handle = handle
        self.limit = min(size, MAX_METADATA)

    def read(self, count):
        if count < 0 or self.handle.tell() + count > self.limit:
            raise RavenError("GGUF metadata exceeds bounds")
        data = self.handle.read(count)
        if len(data) != count:
            raise RavenError("Truncated GGUF metadata")
        return data

    def skip(self, count):
        if count < 0 or self.handle.tell() + count > self.limit:
            raise RavenError("GGUF metadata exceeds bounds")
        self.handle.seek(count, 1)

    def number(self, fmt):
        return struct.unpack("<" + fmt, self.read(struct.calcsize("<" + fmt)))[0]

    def string(self, keep=False):
        length = self.number("Q")
        if keep:
            if length > 4096:
                raise RavenError("GGUF metadata string exceeds bounds")
            try:
                return self.read(length).decode("utf-8")
            except UnicodeError as exc:
                raise RavenError("Invalid GGUF metadata string") from exc
        self.skip(length)

    def value(self, kind, keep):
        if kind in FORMATS:
            fmt = FORMATS[kind]
            if keep:
                return self.number(fmt)
            self.skip(struct.calcsize("<" + fmt))
        elif kind == 8:
            return self.string(keep)
        elif kind == 9:
            if keep:
                raise RavenError("Unexpected GGUF array for scalar metadata")
            element, count = self.number("I"), self.number("Q")
            if count > MAX_ARRAY:
                raise RavenError("GGUF metadata array exceeds bounds")
            if element in FORMATS:
                self.skip(count * struct.calcsize("<" + FORMATS[element]))
            elif element == 8:
                for _ in range(count):
                    self.string()
            else:
                raise RavenError("Unsupported GGUF array type")
        else:
            raise RavenError("Unsupported GGUF metadata type")


def screen(path):
    with path.open("rb") as handle:
        r = Reader(handle, path.stat().st_size)
        if r.read(4) != b"GGUF" or r.number("I") != 3:
            raise RavenError("Recommended model requires little-endian GGUF v3")
        tensors, count = r.number("Q"), r.number("Q")
        if not tensors or not 0 < count <= MAX_KEYS:
            raise RavenError("Invalid GGUF metadata counts")
        metadata, seen = {}, set()
        for _ in range(count):
            key, kind = r.string(True), r.number("I")
            if key in seen:
                raise RavenError("Duplicate GGUF metadata key")
            seen.add(key)
            keep = key in ("general.architecture", "general.type", "split.count") or key.endswith(".context_length")
            value = r.value(kind, keep)
            if keep:
                metadata[key] = value
        arch = metadata.get("general.architecture")
        if not isinstance(arch, str) or arch not in ARCHITECTURES:
            raise RavenError("GGUF architecture is not in the recommended-model allowlist")
        if metadata.get("general.type", "model") != "model" or metadata.get("split.count", 1) != 1:
            raise RavenError("Not a standalone GGUF model")
        ctx = metadata.get(arch + ".context_length")
        if type(ctx) is not int or ctx < CONTEXT_SIZE:
            raise RavenError("GGUF context length is insufficient or unknown")
        if any("lookup" in key.casefold() or key.startswith("ple.") for key in seen):
            raise RavenError("Unsupported lookup-table metadata")
        # Tensor payload structure is validated by llama-server during activation.
        return arch


def architecture(path) -> str | None:
    """Bounded read of general.architecture; None when absent or unreadable."""
    try:
        with path.open("rb") as handle:
            r = Reader(handle, path.stat().st_size)
            if r.read(4) != b"GGUF" or r.number("I") not in (2, 3):
                return None
            r.number("Q")
            count = r.number("Q")
            if not 0 < count <= MAX_KEYS:
                return None
            for _ in range(count):
                key, kind = r.string(True), r.number("I")
                if key == "general.architecture" and kind == 8:
                    return r.string(True)
                r.value(kind, False)
    except (OSError, RavenError, struct.error):
        return None
    return None
