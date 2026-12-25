"""Compare small unquantized norm tensors only. Never fetch an entire shard."""
import hashlib
import json
import pathlib
import struct
import sys
import urllib.request

root = "https://huggingface.co/Qwen/Qwen4-35B-A3B/resolve/"
norms = {
    "pre_fc_norm_hidden": "nextn.hnorm",
    "layers.0.self_attn.k_norm": "attn_k_norm",
    "layers.0.self_attn.q_norm": "attn_q_norm",
    "layers.0.attn_hyper_connection.hc_norm": "hc_attn_norm",
    "layers.0.mlp_hyper_connection.hc_norm": "hc_ffn_norm",
    "hyper_connection_mixer.hc_norm": "nextn.hc_head_norm",
    "layers.0.self_attn.indexer.k_layernorm": "indexer.k_norm",
    "layers.0.self_attn.indexer.q_layernorm": "indexer.q_norm"
}


def span(url, start, end):
    assert 0 < end-start <= 256*1024
    req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end-1}"})
    with urllib.request.urlopen(req, timeout=20) as res:
        assert res.status == 206
        assert res.headers["Content-Range"].startswith(f"bytes {start}-{end-1}/")
        buf = res.read(end-start+1)
        assert len(buf) == end-start
        return buf


def compare(rev, model, inventory):
    url = root+rev+"/model-00033-of-00033.safetensors"
    start = 8+struct.unpack("<Q",span(url,0,8))[0]
    meta = json.loads(span(url,8,start))
    out = {}
    for hf, gg in norms.items():
        key = "mtp."+hf+".weight"
        spec = meta[key]
        a,b = spec["data_offsets"]
        data = span(url,start+a,start+b)
        if spec["dtype"] == "BF16":
            data = b"".join(b"\0\0"+data[i:i+2] for i in range(0,len(data),2))
        else:
            assert spec["dtype"] == "F32"
        name = "blk.40."+gg+".weight"
        (n,),dtype,offset = inventory["tensors"][name]
        assert dtype == 0 and len(data) == n*4
        model.seek(inventory["start"]+offset)
        local = model.read(n*4)
        fmt = f"<{n}f"
        converted = struct.pack(fmt, *(v+1.0 for v in struct.unpack(fmt,data)))
        out[key] = dict(after_plus_one=local==converted,tensor=name, dtype=spec["dtype"], n=n, exact=local==data,
                        local_sha256=hashlib.sha256(local).hexdigest(),
                        expanded_sha256=hashlib.sha256(data).hexdigest())
    return out


if __name__ == "__main__":
    info = json.loads(pathlib.Path("environment/gguf.json").read_text())[0]
    revisions = ["849378c8db0d4537b7c6731738147378729d8920", "c93e56b88723044caa5fb44d752795e41f7a0cc8"]
    with open(sys.argv[1],"rb") as f:
        print(json.dumps({r:compare(r,f,info) for r in revisions},indent=2))
