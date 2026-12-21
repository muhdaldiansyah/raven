"""Single-example prefill interventions on MLX Qwen3.5."""

from copy import deepcopy
from dataclasses import dataclass

import mlx.core as mx

ROLES = ("subject_1", "predicate_1", "clause_1_end", "question_end")
TEXT = {
    "recipient": "Rina tidak hadir. Dodi hadir. Siapa yang tidak hadir?",
    "donor": "Rina absen. Dodi hadir. Siapa yang tidak hadir?",
}
CANDIDATES = ("Rina", "Dodi")


def render(tok, side):
    text = TEXT[side]
    prompt = tok.apply_chat_template(
        [{"role": "user", "content": text + " Jawab hanya dengan satu nama."}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    if prompt.count(text) != 1:
        raise ValueError("Ambiguous prompt")
    ids = tok.encode(prompt, add_special_tokens=False)
    if len(ids) > 256 or tok.decode(ids) != prompt:
        raise ValueError("Invalid token round-trip or input over 256 tokens")
    start = prompt.index(text)
    ends = [4, text.index("."), text.index(".") + 1, len(text)]
    positions = {}
    for role, end in zip(ROLES, ends, strict=True):
        prefix = tok.encode(prompt[: start + end], add_special_tokens=False)
        if ids[: len(prefix)] != prefix or tok.decode(prefix) != prompt[: start + end]:
            raise ValueError(f"Ambiguous token boundary: {role}")
        positions[role] = len(prefix) - 1
    return {"prompt": prompt, "ids": ids, "positions": positions}


class ForcedStop(Exception):
    pass


@dataclass
class Probe:
    layer: int
    pos: int
    replacement: mx.array | None = None
    abort: bool = False
    hits: int = 0
    captured: mx.array | None = None

    def apply(self, x):
        self.hits += 1
        if (
            self.hits != 1
            or x.ndim != 3
            or x.shape[0] != 1
            or not 0 <= self.pos < x.shape[1]
        ):
            raise ValueError("Unexpected hit or residual shape/position")
        self.captured = mx.array(x[0, self.pos])
        mx.eval(self.captured)
        if self.replacement is None:
            return x
        v = self.replacement
        if v.shape != self.captured.shape or v.dtype != x.dtype:
            raise ValueError("Incompatible patch")
        i = self.pos
        result = mx.concatenate([x[:, :i], v[None, None, :], x[:, i + 1 :]], axis=1)
        mx.eval(result)
        if self.abort:
            raise ForcedStop
        return result


def prefill(model, ids, cache, probe=None):
    layers = model.model.layers
    if probe is None:
        return model(mx.array([ids]), cache=cache)[0, -1]
    probes = probe if isinstance(probe, tuple) else (probe,)
    if not probes or len({p.layer for p in probes}) != len(probes):
        raise ValueError("Expected one probe per selected layer")
    if any(not 0 <= p.layer < len(layers) or p.hits for p in probes):
        raise ValueError("Invalid layer or reused probe")

    class Wrapper:
        def __init__(self, original, site):
            self.original = original
            self.site = site
            self.is_linear = original.is_linear

        def __call__(self, *args, **kwargs):
            return self.site.apply(self.original(*args, **kwargs))

    originals = {p.layer: layers[p.layer] for p in probes}
    try:
        for p in probes:
            layers[p.layer] = Wrapper(originals[p.layer], p)
        logits = model(mx.array([ids]), cache=cache)[0, -1]
        mx.eval(logits)
        if any(p.hits != 1 for p in probes):
            raise RuntimeError("Expected exactly one hit per probe")
        return logits
    finally:
        for index, original in originals.items():
            layers[index] = original


def score(model, first, cache, tokens):
    # Each continuation gets independent recurrent state and KV buffers.
    branch = deepcopy(cache)
    logits = first
    total = 0.0
    for i, token in enumerate(tokens):
        if i:
            logits = model(mx.array([[tokens[i - 1]]]), cache=branch)[0, -1]
        f = logits.astype(mx.float32)
        total += (f[token] - mx.logsumexp(f)).item()
    return total


def run(model, tok, case, limit, probe=None, *, candidates=CANDIDATES, terminator=None):
    cache = model.make_cache()
    first = prefill(model, case["ids"], cache, probe)
    mx.eval(first)
    scores = [
        score(
            model,
            first,
            cache,
            tok.encode(s, add_special_tokens=False)
            + ([] if terminator is None else [terminator]),
        )
        for s in candidates
    ]
    generated = []
    logits = first
    reason = "limit"
    for i in range(limit):
        if i:
            logits = model(mx.array([[generated[-1]]]), cache=cache)[0, -1]
        token = mx.argmax(logits).item()
        generated.append(token)
        if token in tok.eos_token_ids:
            reason = "eos"
            break
    answer = tok.decode(generated[:-1] if reason == "eos" else generated).strip()
    return first, {
        "scores": scores,
        "margin": scores[0] - scores[1],
        "tokens": generated,
        "stop": reason,
        "answer": answer,
        "correct": reason == "eos" and answer == candidates[0],
        "hits": sum(p.hits for p in probe)
        if isinstance(probe, tuple)
        else probe.hits
        if probe
        else 0,
        "peak_bytes": mx.get_peak_memory(),
    }
