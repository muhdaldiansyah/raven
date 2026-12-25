import struct, json, sys


def read(f):
    def num(fmt):
        return struct.unpack("<" + fmt, f.read(struct.calcsize("<" + fmt)))[0]

    def string():
        return f.read(num("Q")).decode(errors="replace")

    def value(t):
        if t == 8:
            return string()
        if t == 9:
            k, n = num("I"), num("Q")
            return [value(k) for _ in range(n)]
        return num("BbHhIif?xxQqd"[t])

    assert f.read(4) == b"GGUF" and num("I") == 3
    nt, nm = num("Q"), num("Q")
    meta = {}
    for _ in range(nm):
        name, v = string(), value(num("I"))
        if not name.startswith("tokenizer.") and len(str(v)) < 5000:
            meta[name] = v
    tensors = {}
    for _ in range(nt):
        name = string()
        tensors[name] = [[num("Q") for _ in range(num("I"))], num("I"), num("Q")]
    a = meta.get("general.alignment", 32)
    return dict(meta=meta, tensors=tensors, start=(f.tell() + a - 1) // a * a)


if __name__ == "__main__":
    print(json.dumps([read(open(p, "rb")) for p in sys.argv[1:]], indent=1))
