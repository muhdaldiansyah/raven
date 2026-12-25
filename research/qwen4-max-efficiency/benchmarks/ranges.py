"""Emit first decode's exact offsets, using b13368 GGUF tensor order."""
import csv
import json
import sys


def spans():
    with open("environment/gguf.json") as f:
        shard = json.load(f)[0]
    names = sorted((v[2], n) for n, v in shard["tensors"].items())
    offsets = {}
    for (start, name), (end, _) in zip(names, names[1:]):
        if "_exps." in name:
            dim, typ, _ = shard["tensors"][name]
            stride = {16:270336, 17:303104, 22:335872, 12:589824}[typ]
            assert dim[-1] == 256 and end-start == 256*stride
            offsets[name] = (start+shard["start"], stride)
    return [[offsets[f"blk.{i}.ffn_{x}_exps.weight"] for x in ("gate","up","down")]
            for i in range(40)]


if __name__ == "__main__":
    layout = spans()
    layers = [0,7,15,23,31,39]
    with open(sys.argv[1]) as f:
        for name,n,pos,*ids in csv.reader(f):
            if not name.startswith("ffn_moe_topk-") or n!="1" or pos!="0":
                continue
            layer = int(name.split("-")[-1])
            if layer != layers[0]:
                continue
            assert len(ids)==len(set(ids))==8 and all(0<=int(e)<256 for e in ids)
            print(layer)
            for e in map(int, ids):
                for start,stride in layout[layer]:
                    print(start+e*stride, stride)
            layers.pop(0)
            if not layers:
                break
    assert not layers, layers
