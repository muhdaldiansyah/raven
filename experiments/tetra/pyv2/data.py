import ast
import gzip
import hashlib
import json
import random
import re
import sys
from pathlib import Path

from summarize import rows

from .evaluator import grade

TRAIN = [
    (
        "odd_sum(xs)",
        "Sum odd integers, including negatives.",
        "return sum(x for x in xs if x % 2)",
        "f([])==0 and f([-3,2,7])==4",
    ),
    (
        "last_key(d,v)",
        "Return last key with value v, else None.",
        "return next((k for k in reversed(d) if d[k]==v),None)",
        "f({},2) is None and f({'a':1,'b':1},1)=='b'",
    ),
    (
        "clamp(x,lo,hi)",
        "Clamp x to inclusive ordered bounds.",
        "return min(hi,max(lo,x))",
        "f(-3,-1,2)==-1 and f(9,1,6)==6 and f(4,1,6)==4",
    ),
    (
        "trim_zero(s)",
        "Remove trailing zeros only.",
        'return s.rstrip("0")',
        "f('00100')=='001' and f('')==''",
    ),
    (
        "first_repeat(xs)",
        "Return first repeated hashable item, else None.",
        "seen=set()\nfor x in xs:\n    if x in seen: return x\n    seen.add(x)\nreturn None",
        "f([1,2,2,1])==2 and f([]) is None",
    ),
    (
        "sort_end(xs)",
        "Stable sort nonempty strings by last character.",
        "return sorted(xs,key=lambda x:x[-1])",
        "f(['za','bb','aa'])==['za','aa','bb'] and f([])==[]",
    ),
    (
        "leaves(x)",
        "Count non-list leaves in nested lists.",
        "return sum(map(leaves,x)) if isinstance(x,list) else 1",
        "f([1,[],[3,4]])==3 and f([])==0",
    ),
    (
        "count_low(xs,n)",
        "Count values strictly below n.",
        "return sum(x<n for x in xs)",
        "f([-2,0,0],0)==1 and f([],3)==0",
    ),
    (
        "drop_key(d,k)",
        "Copy a dict omitting k.",
        "return {a:b for a,b in d.items() if a!=k}",
        "f({'a':3},'a')=={} and f({1:2},0)=={1:2}",
    ),
    (
        "wrap_index(xs,i)",
        "Cyclic lookup, None for empty.",
        "return xs[i%len(xs)] if xs else None",
        "f([4,5],-1)==5 and f([],3) is None",
    ),
    (
        "pair_sums(xs)",
        "Sum consecutive disjoint pairs, keeping odd tail.",
        "return [sum(xs[i:i+2]) for i in range(0,len(xs),2)]",
        "f([1,2,3])==[3,3] and f([])==[]",
    ),
    (
        "between(a,b)",
        "Count integers strictly between endpoints in either order.",
        "return max(0,abs(a-b)-1)",
        "f(3,-2)==4 and f(4,4)==0",
    ),
    (
        "first_ge(xs,v)",
        "Index of first value >= v in sorted list, else length, logarithmic time.",
        "from bisect import bisect_left\nreturn bisect_left(xs,v)",
        "f([1,2,2],2)==1 and f([],0)==0",
    ),
    (
        "overlap_size(a,b)",
        "Number of distinct items in both lists.",
        "return len(set(a)&set(b))",
        "f([1,1,2],[1,3])==1 and f([],[])==0",
    ),
    (
        "initials(s)",
        "First letter per word as a lowercase string.",
        'return "".join(w[0].lower() for w in s.split())',
        "f(' Ab  Cat ' )=='ac' and f('')==''",
    ),
    (
        "safe_ratio(a,b)",
        "Return a divided by b, or zero for a zero divisor.",
        "return a/b if b else 0",
        "f(3,2)==1.5 and f(5,0)==0",
    ),
]
DEV = [
    (
        "last_even(xs)",
        "Fix buggy return max(xs). Return last even integer or None.",
        "return next((x for x in reversed(xs) if x%2==0),None)",
        "f([]) is None and f([8,2,3])==2 and f([-1]) is None",
    ),
    (
        "cut(s)",
        'Debug s.split(":")[1]. Return everything after first colon, empty if absent.',
        'return s.partition(":")[2]',
        "f('a:b:c')=='b:c' and f('abc')==''",
    ),
]
VAL = [
    (
        "flip(d)",
        "Invert unique values to keys.",
        "return {v:k for k,v in d.items()}",
        "f({1:3})=={3:1} and f({})=={}",
    ),
    (
        "gaps(xs)",
        "Count strictly decreasing adjacent steps.",
        "return sum(a>b for a,b in zip(xs,xs[1:]))",
        "f([4,3,3,1])==2 and f([])==0",
    ),
    (
        "clean(s)",
        "Debug s.strip(). Remove every ASCII space but preserve tabs.",
        'return s.replace(" ","")',
        "f(' a b ')=='ab' and f('\\t ' )=='\\t'",
    ),
    (
        "mode_first(xs)",
        "Most frequent integer, earliest tie, None on empty.",
        "return max(xs,key=xs.count) if xs else None",
        "f([]) is None and f([4,1,1,4])==4 and f([-2,1,-2])==-2",
    ),
]
FINAL = [
    (
        "runs_of(s)",
        "Debug len(set(s)). Count maximal runs of equal adjacent characters.",
        "return sum(i==0 or s[i-1]!=v for i,v in enumerate(s))",
        "f('')==0 and f('aabbaa')==3 and f('abca')==4",
    ),
    (
        "combine(a,b)",
        "Fix return a.update(b). Return new dict summing common numeric values without mutating inputs.",
        "return {k:a.get(k,0)+b.get(k,0) for k in a.keys()|b.keys()}",
        "f({}, {})=={} and f({'x':2},{'x':-2,'a':4})=={'x':0,'a':4}\n    d={'x':1}\n    assert f(d,{'x':2})=={'x':3} and d=={'x':1}",
    ),
]


def custom(row):
    sig, desc, body, test = row
    name = sig.split("(")[0]
    return dict(
        prompt=f'def {sig}:\n    """{desc}"""\n',
        entry_point=name,
        test="def check(f):\n    assert " + test,
        canonical_solution="".join("    " + line + "\n" for line in body.splitlines()),
    )


def tasks():
    path = Path("artifacts/he.gz")
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef"
    )
    with gzip.open(path) as f:
        db = {x["task_id"].split("/")[-1]: x for x in map(json.loads, f)}
    old = sorted({r["id"] for r in rows("B") + rows("expand")}, key=int)
    assert len(old) == 24
    protected = [str(i) for i in range(80, 164) if str(i) not in old]
    random.Random(273).shuffle(protected)
    split = dict(explored=old, reserved=protected)
    for label, group in [
        ("train", TRAIN),
        ("dev", DEV),
        ("val", VAL),
        ("repair", FINAL),
    ]:
        split[label] = []
        for i, row in enumerate(group):
            key = label + str(i)
            db[key] = custom(row)
            split[label].append(key)
    return db, split


def audit(path):
    db, split = tasks()
    seen = {}
    similar = []
    for group, keys in split.items():
        for key in keys:
            p = db[key]
            if not key.isdigit() or key in split["explored"]:
                assert grade(p, p["canonical_solution"])["normalized"] == "pass", key
            code = ast.parse(p["prompt"] + p["canonical_solution"])
            for node in ast.walk(code):
                if isinstance(node, ast.FunctionDef):
                    node.name = "f"
            digest = hashlib.sha256(ast.dump(code).encode()).hexdigest()
            words = set(re.findall("[a-z]+", p["prompt"].lower()))
            for k, (g, h, w) in seen.items():
                if group != g:
                    assert h != digest and db[k]["prompt"] != p["prompt"]
                    if len(w & words) / len(w | words) > 0.6:
                        similar.append([k, key])
            seen[key] = (group, digest, words)
    assert len(seen) == 108
    print("near duplicates", similar, "reserved", len(split["reserved"]))
    path.mkdir(parents=True, exist_ok=True)
    (path / "splits.json").write_text(
        json.dumps(dict(split=split, near=similar), indent=2)
    )


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
