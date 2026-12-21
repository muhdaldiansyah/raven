import hashlib
import importlib.metadata as meta
import json
import platform
import sys
import time
from pathlib import Path

import mlx.core as mx
import mlx_lm

from monitor import Monitor
from s0 import LAYERS, MODEL, checkpoint, fresh, identity, require, sha

from .data import tasks
from .evaluator import grade

clock = time.perf_counter
PROMPTS = {
    "raw": "",
    "chat": "Solve this Python task.\n\n",
    "code": "Return only concise executable Python code, no markdown or explanation.\n\n",
    "full": "Implement this Python function. Return the complete function including its original signature, no docstring, markdown, tests or explanation.\n\n",
    "body": "Complete the following Python function. Only output the function body, no explanation. No markdown.\n\n",
}
DEV = ["90", "101", "115", "146", "dev0", "dev1"]


def dump(path, d):
    path.write_text(json.dumps(d, indent=2, allow_nan=False) + "\n")


def emit(path, **d):
    with path.open("a") as f:
        print(json.dumps(d, allow_nan=False), file=f)


def read(path):
    return list(map(json.loads, path.read_text().splitlines()))


def digest(x):
    return hashlib.sha256(str(x).encode()).hexdigest()


def render(t, p, style):
    text = PROMPTS[style] + p["prompt"]
    if style != "raw":
        text = t.apply_chat_template(
            [dict(role="user", content=text)],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
    return t.encode(text, add_special_tokens=False)


def setup(stage):
    root = Path(sys.argv[1])
    path = root / stage
    path.mkdir(parents=True, exist_ok=False)
    start = clock()
    for row in (
        Path("docs/research/python-specialization-v2/evaluator.sha256")
        .read_text()
        .splitlines()
    ):
        h, name = row.split()
        require(sha(Path(name)) == h, "frozen evaluator")
    guard = Monitor(path)
    mx.set_cache_limit(256 << 20)
    db, split = tasks()
    require(
        split == json.loads((root / "data/splits.json").read_text())["split"], "split"
    )
    files = identity(MODEL)
    require(
        files["model.safetensors"][1]
        == "7918aaa709154deabab9d92cac5012bb96c01ef5d94370dcb4bf58b29655532a",
        "model",
    )
    w = checkpoint(Path("artifacts/s0"))
    m, t = mlx_lm.load(str(MODEL))
    m.eval()
    m.freeze()
    dump(
        path / "manifest.json",
        dict(
            stage=stage,
            device=mx.device_info(),
            versions={
                k: meta.version(k) for k in ["mlx", "mlx-lm", "numpy", "transformers"]
            },
            python=platform.python_version(),
            files=files,
            loaded=guard.check(True),
            source={p.name: sha(p) for p in Path("pyv2").glob("*.py")},
        ),
    )
    ready = clock()

    def end():
        duration = clock() - ready
        require(files == identity(MODEL), "base modified")
        dump(
            path / "verified.json",
            dict(
                seconds=duration,
                total=clock() - start,
                files_unchanged=True,
                health=guard.check(True),
            ),
        )
        print(stage, round(duration, 2), flush=True)

    return root, path, db, split, m, t, w, guard, end


def cache_for(m, w, tag):
    if tag == "native" or tag.startswith("sample"):
        return m.make_cache()
    if tag.startswith("rand"):
        return fresh(m, w, "random", seed=int(tag[4:]))
    if tag == "zero":
        return fresh(m, w, "zero")
    sel = {"early": LAYERS[:8], "middle": LAYERS[8:16], "late": LAYERS[16:]}.get(
        tag, LAYERS
    )
    raw = w
    if tag == "negative":
        raw = {k: -x for k, x in w.items()}
    if tag == "shuffle":
        raw = {k: x[mx.array(list(range(1, 32)) + [0])] for k, x in w.items()}
    if tag == "head0":
        raw = {k: x * mx.array([1.0] + [0.0] * 31)[:, None, None] for k, x in w.items()}
    alpha = float(tag[1:]) if tag.startswith("@") else 0.07
    return fresh(m, raw, "trained", alpha, sel)


def generate(env, key, style, tag="native", factory=None):
    root, path, db, split, m, t, w, guard, end = env
    p = db[key]
    ids = render(t, p, style)
    tokens = []
    sampling = tag.startswith("sample")
    if sampling:
        mx.random.seed(int(tag[6:]))
    mx.reset_peak_memory()
    start = clock()
    c = factory() if factory else cache_for(m, w, tag)
    for pos in range(0, len(ids), 64):
        z = m(mx.array([ids[pos : pos + 64]]), cache=c)[0, -1]
        mx.eval(z)
        guard.check()
    for j in range(160):
        if j:
            z = m(mx.array([[tokens[-1]]]), cache=c)[0, -1]
        pick = (
            mx.random.categorical(z.astype(mx.float32) / 0.6)
            if sampling
            else mx.argmax(z)
        )
        finite = mx.all(mx.isfinite(z))
        mx.eval(pick, finite)
        require(finite.item(), "nonfinite")
        tokens.append(pick.item())
        if j == 0:
            first = clock()
        if tokens[-1] in t.eos_token_ids:
            break
        guard.check()
    stop = clock()
    health = guard.check(True)
    code = t.decode(tokens, skip_special_tokens=True)
    result = grade(p, code)
    row = dict(
        id=key,
        style=style,
        tag=tag,
        seed=int(tag[-2:]) if sampling or tag.startswith("rand") else 42,
        temperature=0.6 if sampling else 0,
        input_hash=digest(ids),
        input_tokens=len(ids),
        completion=code,
        tokens=len(tokens),
        first=tokens[0],
        truncated=tokens[-1] not in t.eos_token_ids,
        ttft=first - start,
        tps=(len(tokens) - 1) / max(stop - first, 1e-8),
        seconds=stop - start,
        **result,
        **health,
    )
    emit(path / "rows.jsonl", **row)
    print(
        key,
        style,
        tag,
        result["raw"],
        result["normalized"],
        len(tokens),
        round(stop - start, 2),
        flush=True,
    )
    return row


def baseline():
    env = setup("E")
    for i, k in enumerate(DEV):
        styles = list(PROMPTS)
        for style in styles[i % 5 :] + styles[: i % 5]:
            generate(env, k, style)
    env[-1]()


if __name__ == "__main__":
    baseline()
