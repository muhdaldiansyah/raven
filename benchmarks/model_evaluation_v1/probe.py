"""Local MLX and hardware measurements. Run from the Raven checkout."""

import json
import os
import subprocess
import sys
import threading
from itertools import pairwise
from pathlib import Path
from time import perf_counter as clock

from experiments.tetra.monitor import sample
from raven.paths import workspace_lock

MODELS = {
    "n": Path("models/Nemotron-Cascade-3-MLX-10.5G"),
    "q": Path("models/kapitsa/models/qwen3.5-4b-4bit"),
}
os.environ["HF_HUB_OFFLINE"] = "1"


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


class Health:
    def __init__(self):
        self.done = threading.Event()
        self.reason = None
        self.child = None
        self.history = []
        self.tick()
        self.check()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()

    def tick(self):
        row = sample()
        vm = subprocess.check_output(["vm_stat"], text=True)
        row["swapout_pages"] = int(vm.split("Swapouts:")[1].split()[0].rstrip("."))
        child = self.child
        if child:
            rss = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(child)], capture_output=True, check=False
            ).stdout.strip()
            row["server_kib"] = int(rss or 0)
        self.history.append(row)
        delta = row["swap_mib"] - self.history[0]["swap_mib"]
        if row["pressure"] > 1 or row["thermal"] >= 2 or delta >= 384:
            self.reason = "pressure, thermal or swap limit"
        if len(self.history) >= 6:
            window = self.history[-6:]
            if (
                sum(b["swapout_pages"] > a["swapout_pages"] for a, b in pairwise(window)) >= 4
                and row["swapout_pages"] - window[0]["swapout_pages"] >= 4096
            ):
                self.reason = "sustained swapouts"

    def watch(self):
        while not self.done.wait(0.9):
            try:
                self.tick()
            except Exception as exc:
                self.reason = str(exc)
                return

    def check(self, *_):
        if self.reason:
            raise RuntimeError(self.reason)

    def close(self):
        self.done.set()
        self.thread.join()
        self.tick()
        emit(health=self.history)


class MLX:
    def __init__(self, key, health):
        import mlx.core as mx
        from mlx_lm import load, stream_generate

        self.mx, self.stream, self.health = mx, stream_generate, health
        mx.set_cache_limit(64 << 20)
        mx.random.seed(42)
        folder = MODELS[key].resolve(strict=True)
        start = clock()
        if key == "n":
            from .paged import paged_load

            self.model, self.tok = paged_load(folder, health.check)
        else:
            self.model, self.tok = load(
                str(folder),
                lazy=True,
                tokenizer_config={"local_files_only": True, "trust_remote_code": False},
            )
        mx.eval(self.model.parameters())
        emit(
            model=key,
            load_s=clock() - start,
            active=mx.get_active_memory(),
            peak=mx.get_peak_memory(),
            eos=sorted(self.tok.eos_token_ids),
        )
        health.check()

    def generate(self, prompt, limit, thinking=False, *, messages=None, tools=None):
        self.health.check()
        start = clock()
        text = self.tok.apply_chat_template(
            messages or [dict(role="user", content=prompt)],
            tools=tools,
            add_generation_prompt=True,
            tokenize=False,
            enable_thinking=thinking,
        )
        ids = self.tok.encode(text, add_special_tokens=False)
        first = None
        chunks = []
        for part in self.stream(
            self.model,
            self.tok,
            ids,
            max_tokens=limit,
            prefill_step_size=64,
            prompt_progress_callback=self.health.check,
        ):
            self.health.check()
            if first is None:
                first = clock()
            chunks.append(part.text)
        end = clock()
        return dict(
            input=len(ids),
            output=part.generation_tokens,
            finish=part.finish_reason,
            ttft=first - start,
            seconds=end - start,
            prefill=part.prompt_tps,
            decode=(part.generation_tokens - 1) / (end - first) if part.generation_tokens > 1 else None,
            peak=self.mx.get_peak_memory(),
            text="".join(chunks),
        )


def probe(key):
    h = Health()
    try:
        model = MLX(key, h)
        if key == "n":
            from .paged import verify

            emit(projections=verify(model.model))
        for size in (0, 64, 128, 256, 512):
            if size == 0:
                prompt, limit = "Answer only OK.", 8
            elif size == 64:
                prompt, limit = "List all integers from 1 to 100, comma separated. No explanation.", 64
            else:
                pad = " stone" * (size // 2)
                prompt = f"Read the record.{pad} KEY: PLUM-724.{pad} Return only the KEY value."
                limit = 16
            emit(size=size, **model.generate(prompt, limit))
            h.check()

    finally:
        h.close()


if __name__ == "__main__":
    with workspace_lock():
        probe(sys.argv[1])
