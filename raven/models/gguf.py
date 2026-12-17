"""Bounded GGUF metadata lookup for local runtime profiles."""
import struct

from raven.errors import RavenError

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

    def string(self):
        length = self.number("Q")
        if length > 4096:
            raise RavenError("GGUF metadata string exceeds bounds")
        try:
            return self.read(length).decode("utf-8")
        except UnicodeError as exc:
            raise RavenError("Invalid GGUF metadata string") from exc

    def skip_value(self, kind):
        if kind in FORMATS:
            self.skip(struct.calcsize("<" + FORMATS[kind]))
        elif kind == 8:
            self.skip(self.number("Q"))
        elif kind == 9:
            element, count = self.number("I"), self.number("Q")
            if count > MAX_ARRAY:
                raise RavenError("GGUF metadata array exceeds bounds")
            if element in FORMATS:
                self.skip(count * struct.calcsize("<" + FORMATS[element]))
            elif element == 8:
                for _ in range(count):
                    self.skip(self.number("Q"))
            else:
                raise RavenError("Unsupported GGUF array type")
        else:
            raise RavenError("Unsupported GGUF metadata type")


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
                key, kind = r.string(), r.number("I")
                if key == "general.architecture" and kind == 8:
                    return r.string()
                r.skip_value(kind)
    except (OSError, RavenError, struct.error):
        return None
    return None
