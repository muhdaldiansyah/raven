import argparse
import hashlib
import json
import time
from pathlib import Path

import mlx.core as mx
import mlx_lm

from monitor import Monitor
from s0 import LAYERS, MODEL, checkpoint, fresh, identity, norm, require

clock = time.perf_counter


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


class Lab:
    def __init__(self, args):
        self.args = args
        self.out = args.out
        self.out.mkdir(parents=True, exist_ok=False)
        self.monitor = Monitor(self.out)
        mx.set_cache_limit(256 * 2**20)
        self.files = identity(args.model)
        self.raw = (
            checkpoint(args.checkpoint)
            if args.stage != "profile"
            and (args.stage != "prompt" or args.mode != "native")
            else {}
        )
        self.model, self.tok = mlx_lm.load(str(args.model))
        self.model.eval()
        write(
            self.out / "manifest.json",
            dict(
                args=vars(args)
                | dict(
                    model=args.model.name,
                    checkpoint=args.checkpoint.name,
                    out=args.out.name,
                    prompt_file=None,
                ),
                mlx=mx.__version__,
                mlx_lm=mlx_lm.__version__,
                device=mx.device_info(),
                files=self.files,
                norms={i: norm(x).item() for i, x in self.raw.items()},
                loaded=self.monitor.check(True),
            ),
        )

    def infer(self, prompt, mode, limit, alpha=0.07, layers=LAYERS, trace=False):
        ids = self.tok.apply_chat_template(
            [dict(role="user", content=prompt)],
            add_generation_prompt=True,
            enable_thinking=False,
            tokenize=True,
        )
        if hasattr(ids, "input_ids"):
            ids = ids.input_ids
        require(0 < len(ids) <= 2048 and limit > 0, "length")
        logits = []
        states = []
        tokens = []
        mx.reset_peak_memory()
        start = clock()
        cache = fresh(self.model, self.raw, mode, alpha, layers, self.args.seed)
        setup = clock() - start

        def observe():
            if trace:
                values = [norm(cache[i][1]) for i in LAYERS if cache[i][1] is not None]
                mx.eval(values)
                states.append([x.item() for x in values])

        observe()
        for pos in range(0, len(ids), 64):
            z = self.model(mx.array([ids[pos : pos + 64]]), cache=cache)[0, -1]
            mx.eval(z)
            observe()
            self.monitor.check()
        for step in range(limit):
            if step:
                z = self.model(mx.array([[tokens[-1]]]), cache=cache)[0, -1]
            pick = mx.argmax(z)
            finite = mx.all(mx.isfinite(z))
            mx.eval(pick, finite)
            require(finite.item(), "nonfinite logits")
            if not step:
                first = clock()
            if trace:
                logits.append(z.astype(mx.float32))
                observe()
            tokens.append(pick.item())
            if tokens[-1] in self.tok.eos_token_ids:
                break
            self.monitor.check()
        end = clock()
        health = self.monitor.check(True)
        row = dict(
            mode=mode,
            alpha=alpha,
            layers=layers,
            seed=self.args.seed,
            prompt_tokens=len(ids),
            input_sha=hashlib.sha256(str(ids).encode()).hexdigest(),
            tokens=len(tokens),
            limit=limit,
            truncated=tokens[-1] not in self.tok.eos_token_ids,
            completion=self.tok.decode(tokens, skip_special_tokens=True),
            setup_s=setup,
            ttft_s=first - start,
            decode_tps=(len(tokens) - 1) / (end - first) if len(tokens) > 1 else None,
            total_s=end - start,
            **health,
        )
        if trace:
            row.update(norm_trace=states, ids=tokens)
            require(
                all(0 <= n < float("inf") for s in states for n in s), "nonfinite state"
            )
            return row, mx.stack(logits)
        return row

    def controls(self):
        import math

        prompt = "Continue this sequence with the next twelve numbers separated by commas. 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38, 40,"
        self.infer("Say yes", "native", 2)
        spare = fresh(self.model, self.raw, "trained")
        original = [norm(spare[i][1]).item() for i in LAYERS]
        rows = []
        for mode in ["native", "zero", "trained", "random", "native"]:
            r, z = self.infer(prompt, mode, 12, trace=True)
            if not rows:
                base = z
            r["first_delta"] = mx.max(mx.abs(z[0] - base[0])).item()
            if mode in ("native", "zero"):
                r["max_delta"] = mx.max(mx.abs(z - base)).item()
                require(r["max_delta"] == 0, "sham or rollback")
            else:
                for i, n in zip(LAYERS, r["norm_trace"][0], strict=True):
                    require(
                        math.isclose(n, 0.07 * norm(self.raw[i]).item(), rel_tol=1e-5),
                        "norm",
                    )
                require(
                    r["first_delta"] > 0
                    and r["norm_trace"][0] != r["norm_trace"][1] != r["norm_trace"][-1],
                    "effect",
                )
            rows.append(r)
            print(
                mode, r["first_delta"], r.get("max_delta"), r["completion"], flush=True
            )
        require(
            len({r["input_sha"] for r in rows}) == 1
            and all(
                spare[i][0] is None and norm(spare[i][1]).item() == n
                for i, n in zip(LAYERS, original)
            ),
            "isolation",
        )
        write(self.out / "controls.json", rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "stage", choices=["A", "B", "C", "D", "E", "profile", "expand", "prompt"]
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", type=Path, default=MODEL)
    p.add_argument("--checkpoint", type=Path, default=Path("artifacts/s0"))
    p.add_argument(
        "--mode", choices=["native", "zero", "trained", "random"], default="native"
    )
    p.add_argument("--alpha", type=float, default=0.07)
    p.add_argument(
        "--layers", type=lambda s: list(map(int, s.split(","))), default=LAYERS
    )
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--max-tokens", type=int, default=128)
    p.add_argument("--prompt-file", type=Path)
    a = p.parse_args()
    lab = Lab(a)
    if a.stage == "A":
        lab.controls()
    elif a.stage == "profile":
        from profile_state import measure

        write(a.out / "profile.json", measure(lab))
    elif a.stage == "E":
        from feasibility import smoke

        write(a.out / "gradient.json", smoke(lab))
    elif a.stage == "prompt":
        r = lab.infer(
            a.prompt_file.read_text(), a.mode, a.max_tokens, a.alpha, a.layers
        )
        write(a.out / "output.json", r)
        print(r["completion"])
    else:
        from bench import evaluate

        evaluate(lab, a.stage)
    require(identity(a.model) == lab.files, "model changed")
    write(
        a.out / "verified.json", dict(files_unchanged=True, end=lab.monitor.check(True))
    )


if __name__ == "__main__":
    main()
