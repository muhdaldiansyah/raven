"""Cross-check the archived outputs without running the model."""
import hashlib
import json
import math
from collections import Counter
from analyze import ARMS, HERE, IDS, ROOT, first, metrics, rows, truth, old, hist, paired

assert hashlib.sha256((HERE/'freeze.sha256').read_bytes()).hexdigest()==first["freeze"]
assert len(old)==10 and Counter(truth.values())=={"LOCAL":24,"SEARCH":16}
for i in IDS:
    a,b,c,d=(rows[arm][i] for arm in ARMS)
    assert len({x["messages_sha256"] for x in [b,c,d]})==1
    assert len({x["input"] for x in [b,c,d]})==1
    assert a["text"]==hist[i]["model"][0]["text"] and a["route"]==hist[i]["route"]
    assert d["returned"]==248320 and d["cached"]==0 and d["output"]==1
    assert math.isclose(sum(d["relative"].values()),1)
    assert max(d["reported_logp"],key=d["reported_logp"].get)==d["route"]
    assert math.isclose(d["margin"],math.log(d["p"]["SEARCH"]/d["p"]["LOCAL"]))
    assert all(not t.get("error") for t in [a,b,c,d])
    actual=''.join(sorted(ARMS,key=lambda arm:rows[arm][i]["at"]))
    assert actual==["ABDC","BCAD","CDBA","DACB"][(i-1)%4]
for arm in ARMS:
    m=metrics[arm]
    for label in ["SEARCH","LOCAL"]:
        pred={i for i in IDS if rows[arm][i]["route"]==label}
        expected={i for i in IDS if truth[i]==label}
        tp=len(pred&expected)
        assert m["classes"][label]["recall"]==tp/len(expected)
        assert m["classes"][label]["precision"]==(tp/len(pred) if pred else None)
    assert sum(sum(m.values()) for m in m["confusion"].values())==40
for p in paired.values():
    assert sorted(i for g in p["grid"].values() for i in g)==list(IDS)
print("Verified 160 requests, 40 historical outputs, 40 complete score vectors and four paired grids.")
