import argparse
import importlib.metadata as meta
import json
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

import mlx.core as mx
import mlx_lm

from .checkpoint import require, sha

ROOT = Path(__file__).resolve().parents[3]
MODEL = ROOT / "models/kapitsa/models/qwen3.5-4b-4bit"
TETRA = ROOT / "experiments/tetra"


def write(p, data):
    p.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def emit(p, **row):
    with p.open("a") as f:
        print(json.dumps(row, allow_nan=False), file=f)


def state(c):
    x = c[12][1]
    require(x.shape == (1, 32, 128, 128) and x.dtype == mx.float32, "state")
    return x[0, 8].T


def step(model, c, ids):
    z = model(mx.array([ids]), cache=c)[0, -1].astype(mx.float32)
    mx.eval(z)
    require(mx.all(mx.isfinite(z)).item(), "logits")
    return z


def start(stage):
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--tetra", type=Path, default=TETRA)
    a = parser.parse_args()
    r = a.run
    r.mkdir(parents=True, exist_ok=True)
    require(not (r / (stage + ".json")).exists(), "use fresh run")
    require(
        sha(a.tetra / "s0.py") == S0 and sha(a.tetra / "monitor.py") == MON,
        "Tetra source",
    )
    raw = {
        "capture": "features",
        "intervene": "edits",
        "compare_s0": "s0",
        "substitute": "writes",
        "mediation": "mediation",
    }.get(stage)
    if raw:
        require(
            not (r / (raw + ".jsonl")).exists(),
            "partial data exists, use fresh directory",
        )
    sys.path.insert(0, str(a.tetra.resolve()))
    import monitor
    import s0

    clock = time.perf_counter()
    mx.set_cache_limit(256 << 20)
    guard = monitor.Monitor(r)

    def check():
        m = guard.check(True)
        emit(
            r / "memory.jsonl",
            stage=stage,
            system_free_pct=int(
                re.search(
                    r"([0-9]+)%",
                    subprocess.check_output(["memory_pressure", "-Q"], text=True),
                )[1]
            ),
            **m,
        )

    check()
    files = s0.identity(MODEL)
    require(
        files["model.safetensors"][1]
        == "7918aaa709154deabab9d92cac5012bb96c01ef5d94370dcb4bf58b29655532a",
        "model",
    )
    model, tok = mlx_lm.load(str(MODEL))
    model.eval()
    check()
    loaded = time.perf_counter()

    def end(**details):
        check()
        elapsed = time.perf_counter() - loaded
        require(s0.identity(MODEL) == files, "model files changed")
        write(
            r / (stage + ".json"),
            dict(
                stage=stage,
                seconds=elapsed,
                startup=loaded - clock,
                device=mx.device_info(),
                model=MODEL.name,
                files=files,
                versions={
                    k: meta.version(k)
                    for k in ("mlx", "mlx-lm", "numpy", "transformers")
                },
                python=platform.python_version(),
                seed=42,
                **details,
            ),
        )
        print(stage, round(elapsed, 3), flush=True)

    return r, model, tok, check, end, a.tetra


S0 = "35e3b0dbde09dc128c5e6f4e461cc173883c7b5f5b3fe17b087e6290695a63be"
MON = "a0ffa825e855df163d07602cff835b8921b44b62d135b053263f00af2b1034e7"
