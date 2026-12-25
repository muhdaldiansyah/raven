"""Inspect GGUF tokenizer fields and add the Qwen4 attention tap to a new draft."""
from pathlib import Path
import hashlib
import json
import struct
import sys

from inventory import read

source = Path("environment/dflash.gguf")
output = source.with_name("dflash-q4.gguf")
url = ("https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/"
       "3260a77d6f04ad2a5b227b1915b6a1d148140fad/MTP/dflash-Qwen4-35B-A3B-Q4_K_M.gguf")
expected = "6105d5449d575c797247cd624b72fe8c36f5507d371285ce1036a902edb8b4ca"


def digest(path, start=0):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        f.seek(start)
        for chunk in iter(lambda: f.read(1024*1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def metadata(path):
    with path.open("rb") as f:
        info = read(f)
        last = f.tell()
        f.seek(0)
        b = f.read(last)
    pos = 24

    def take(n):
        nonlocal pos
        pos += n
        return b[pos-n:pos]

    def num(n):
        return int.from_bytes(take(n), "little")

    def skip(t):
        if t == 8:
            take(num(8))
        elif t == 9:
            sub = num(4)
            for _ in range(num(8)):
                skip(sub)
        else:
            take((1,1,2,2,4,4,4,1,0,0,8,8,8)[t])

    tokenizer = {}
    for _ in range(int.from_bytes(b[16:24], "little")):
        name = take(num(8)).decode()
        start = pos
        skip(num(4))
        if name.startswith("tokenizer."):
            tokenizer[name] = hashlib.sha256(b[start:pos]).hexdigest()
    return info, b, tokenizer


def field(s):
    return struct.pack("<Q", len(s))+s


if __name__ == "__main__":
    if digest(source) != expected:
        raise ValueError("Unexpected draft digest")
    target, _, toks = metadata(Path(sys.argv[1]))
    draft, header, dtoks = metadata(source)
    key = field(b"tokenizer.ggml.pre")+struct.pack("<I",8)
    assert header.count(key+field(b"qwen35")) == 1
    header = header.replace(key+field(b"qwen35"),key+field(b"qwen4"))
    assert "dflash.target_feature_tap" not in draft["meta"]
    kv = field(b"dflash.target_feature_tap")+struct.pack("<I",8)+field(b"attn_input")
    count = struct.unpack("<Q",header[16:24])[0]
    new = header[:16]+struct.pack("<Q",count+1)+kv+header[24:]
    align = draft["meta"].get("general.alignment",32)
    if not output.exists():
        with source.open("rb") as src, output.open("xb") as dst:
            dst.write(new)
            dst.write(bytes(-len(new) % align))
            src.seek(draft["start"])
            for chunk in iter(lambda: src.read(1024*1024), b""):
                dst.write(chunk)
    result, final_header, ftoks = metadata(output)
    assert new == final_header and result["tensors"] == draft["tensors"]
    dtoks["tokenizer.ggml.pre"] = toks["tokenizer.ggml.pre"]
    assert dtoks == ftoks
    comparison = {k: k in toks and toks[k] == ftoks.get(k) for k in sorted(toks.keys() | ftoks.keys())}
    payload = digest(output,result["start"])
    assert payload == digest(source,draft["start"])
    print(json.dumps(dict(url=url, source_sha256=expected, output_sha256=digest(output),
                          payload_sha256=payload, tokenizer_byte_identity=comparison,
                          target_arch=target["meta"]["general.architecture"],
                          original_pre="qwen35", new_pre="qwen4", draft_meta=result["meta"]),indent=2))
