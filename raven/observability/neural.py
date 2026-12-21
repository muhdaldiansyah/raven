"""Read-only replay of one captured, text response. Schemas are inert."""

import fcntl
import json
import os
import tempfile
from itertools import zip_longest
from pathlib import Path

from . import store


def exchange(args):
    if not args.turn:
        raise ValueError("select one --turn")
    runtime = context = payload = answer = None
    selected = args.request or 1
    for row in store.offline(args.session):
        if row is None:
            raise ValueError("malformed recording")
        if row["turn_id"] > args.turn:
            break
        if row["event"] == "runtime_selected" and payload is None:
            runtime = row["data"]
        if row["turn_id"] != args.turn or row.get("capture") != "neural":
            continue
        if row["event"] == "context_prepared":
            context = row["data"]
        if row["request_id"] != selected:
            continue
        private = row.get("private", {})
        if row["event"] == "inference_requested":
            payload = private.get("payload")
        if row["event"] == "model_response" and not row["data"].get("proposals"):
            answer = private.get("text")
    if not (
        runtime
        and runtime.get("model") == "Qwen3.5-4B"
        and context
        and payload
        and answer
    ):
        raise ValueError(
            "INSUFFICIENT_INFORMATION: need /debug neural on and --record-sensitive before the turn"
        )
    if (
        payload.get("temperature") != 0
        or not isinstance(payload.get("tools", []), list)
        or not all(isinstance(tool, dict) for tool in payload.get("tools", []))
        or payload.get("chat_template_kwargs", {}).get("enable_thinking") is not False
        or not all(
            m.get("role") in ("user", "system", "assistant")
            and isinstance(m.get("content"), str)
            for m in payload["messages"]
        )
    ):
        raise ValueError("only plain, greedy, non-thinking chat supported")
    return runtime, context, payload, answer


def replay(args):
    runtime, context, payload, answer = exchange(args)
    root = Path(__file__).resolve().parents[2]
    model_path = root / "models/kapitsa/models/qwen3.5-4b-4bit"
    with (root / ".raven/runtime.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Raven is active. Exit Raven before offline MLX replay."
            ) from None
        if not (model_path / "model.safetensors").is_file():
            raise ValueError("local Raven checkpoint missing")
        os.environ["HF_HUB_OFFLINE"] = "1"
        from raven.debugger.cli import digest, load, mx
        from raven.debugger.engine import Probe, prefill

        model, tok = load(
            str(model_path), lazy=True, tokenizer_config={"local_files_only": True}
        )
        prompt = tok.apply_chat_template(
            payload["messages"],
            tools=payload.get("tools") or None,
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        ids = tok.encode(prompt, add_special_tokens=False)
        if not 0 < len(ids) <= 2048:
            raise ValueError("replay limited to 2048 input tokens")
        probe = Probe(args.layer, len(ids) - 1)
        cache = model.make_cache()
        logits = prefill(model, ids, cache, probe)
        probs = mx.softmax(logits.astype(mx.float32))
        top = mx.argsort(-probs)[:5].tolist()
        reference = tok.encode(answer, add_special_tokens=False)
        generated = []
        limit = min(32, payload["max_tokens"])
        for _ in range(limit):
            token = mx.argmax(logits).item()
            if token in tok.eos_token_ids:
                break
            generated.append(token)
            logits = model(mx.array([[token]]), cache=cache)[0, -1]
        divergence = next(
            (
                i
                for i, (a, b) in enumerate(zip_longest(reference[:limit], generated))
                if a != b
            ),
            None,
        )
        result = {
            "session": args.session,
            "turn": args.turn,
            "request": args.request or 1,
            "live": runtime,
            "context": context,
            "settings": {
                k: payload.get(k)
                for k in ("temperature", "seed", "max_tokens", "cache_prompt")
            },
            "sha256": {
                name: digest(model_path / name)
                for name in (
                    "model.safetensors",
                    "tokenizer.json",
                    "chat_template.jinja",
                    "config.json",
                )
            },
            "layer": args.layer,
            "position": probe.pos,
            "probe_hits": probe.hits,
            "residual_norm": mx.linalg.norm(probe.captured.astype(mx.float32)).item(),
            "first_top5": [[i, probs[i].item()] for i in top],
            "input_count": len(ids),
            "inert_schemas": len(payload.get("tools", [])),
            "first_difference_vs_retokenized_text": divergence,
            "fidelity": "DIVERGENT"
            if divergence is not None
            else "PARTIAL_TOKEN_REPLAY",
            "compared": len(generated),
            "reference_tokens": len(reference),
            "limitations": "Direct MLX, fresh cache, greedy, no MTP. Live IDs, logits, weights hash and activations unavailable.",
        }
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=store.directory("sessions"),
            prefix=args.session + "-",
            suffix=".neural.json",
            delete=False,
        ) as out:
            json.dump(result, out, indent=2)
        print(json.dumps(dict(result, manifest=out.name), indent=2))
