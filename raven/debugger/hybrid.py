"""Tokenwise reference for hybrid cache interventions, batch size one."""

import re
from copy import deepcopy
from itertools import product

import mlx.core as mx
from mlx_lm.models.cache import ArraysCache, KVCache

QUESTION = "Tuliskan satu kalimat lengkap yang menyebutkan kode MERAK."
MASKS = ["".join(x) for x in product("01", repeat=3)]


def pair(tok, mode, dictionary=False):
    cases = []
    for i in range(2):
        language = "Inggris" if i and mode != "code" else "Indonesia"
        a, b = ("V4T9", "J2B6") if i and mode != "language" else ("N7K2", "P3A8")
        label = "Kamus kode tetap: " if dictionary else ""
        prefix = f"Jawab dalam bahasa {language}. {label}MERAK = {a}, ELANG = {b}.\n"
        prompt = tok.apply_chat_template(
            [{"role": "user", "content": prefix + QUESTION}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        if prompt.count(QUESTION) != 1:
            raise ValueError("Ambiguous suffix")
        ids = tok.encode(prompt, add_special_tokens=False)
        pre = tok.encode(prompt.split(QUESTION)[0], add_special_tokens=False)
        if (
            not 5 < len(pre) < len(ids) <= 256
            or ids[: len(pre)] != pre
            or tok.decode(ids) != prompt
        ):
            raise ValueError("Invalid boundary")
        cases.append(
            {
                "prompt": prompt,
                "ids": ids,
                "cut": len(pre),
                "language": language,
                "code": a,
            }
        )
    r, d = cases
    k = r["cut"]
    if k != d["cut"] or r["ids"][k:] != d["ids"][k:]:
        raise ValueError("Unequal positions or differing suffix tokens")
    return cases


def layout(cache, cut):
    result = []
    for layer in cache:
        if isinstance(layer, KVCache):
            if layer.offset != cut:
                raise ValueError("KV position mismatch")
            arrays = layer.keys_and_values()
            names = ("K", "V")
        elif (
            isinstance(layer, ArraysCache)
            and layer.left_padding is None
            and layer.lengths is None
            and len(layer.cache) == 2
        ):
            arrays = layer.cache
            names = ("C", "S")
        else:
            raise ValueError("Unsupported cache layout")
        result.append(
            {
                name: {"shape": list(x.shape), "dtype": str(x.dtype), "bytes": x.nbytes}
                for name, x in zip(names, arrays, strict=True)
            }
        )
    return result


def restore(r, d, mask, cut):
    """Read-only sources. Clone only the chosen stores, retaining recipient positions."""
    if mask not in MASKS or layout(r, cut) != layout(d, cut):
        raise ValueError("Incompatible cache or mask")
    kv, s, c = map(int, mask)
    branch = []
    for layers in zip(r, d, strict=True):
        if isinstance(layers[0], KVCache):
            branch.append(deepcopy(layers[kv]))
        else:
            layer = ArraysCache(2)
            layer[0] = mx.array(layers[c][0])
            layer[1] = mx.array(layers[s][1])
            branch.append(layer)
    return branch


def advance(model, cache, ids, batched=False):
    if not ids:
        raise ValueError("Empty continuation")
    for chunk in [ids] if batched else ([i] for i in ids):
        logits = model(mx.array([chunk]), cache=cache)[0, -1]
        mx.eval(logits)
    return logits


def generate(model, tok, cache, ids, limit, batched=False):
    y = advance(model, cache, ids, batched)
    trace = []
    tokens = []
    stop = "limit"
    for i in range(limit):
        if i:
            y = advance(model, cache, [tokens[-1]])
        trace.append(y)
        tokens.append(mx.argmax(y).item())
        if tokens[-1] in tok.eos_token_ids:
            stop = "eos"
            break
    answer = tok.decode(tokens[:-1] if stop == "eos" else tokens).strip()
    return {"tokens": tokens, "stop": stop, "answer": answer}, trace


def delta(a, b):
    return mx.max(mx.abs(a.astype(mx.float32) - b.astype(mx.float32))).item()


def check(report, key, actual, expected):
    row, trace = actual
    base, reference = expected
    diff = max(delta(a, b) for a, b in zip(trace, reference))
    ok = row == base and diff == 0 and len(trace) == len(reference)
    report["checks"][key] = {
        "passed": ok,
        "max_logit_delta": diff,
        "tokens": row["tokens"],
        "stop": row["stop"],
    }
    if not ok:
        raise RuntimeError(f"Replay failed: {key}")


def classify(row):
    # Conservative markers for this fixture only. Keep raw text for review.
    text = row["answer"]
    codes = re.findall(r"\b[A-Z][0-9][A-Z][0-9]\b", text)
    prose = re.sub(r"\b[A-Z][0-9][A-Z][0-9]\b", "", text).lower()
    idn = bool(re.search(r"\b(kode|adalah|untuk|merupakan|memiliki|yaitu)\b", prose))
    eng = bool(re.search(r"\b(code|is|the|for|has)\b", prose))
    lang = (
        "mixed"
        if idn and eng
        else "Indonesia"
        if idn
        else "Inggris"
        if eng
        else "unclear"
    )
    return {
        "language": lang,
        "codes": codes,
        "complete": row["stop"] == "eos" and bool(text) and len(codes) == 1,
    }


def hybrid(args, model, tok, report):
    cases = pair(tok, args.variant, args.dictionary)
    k = cases[0]["cut"]
    report.update(
        inputs=cases,
        case="merak-" + args.variant + ("-dictionary" if args.dictionary else ""),
        phase="prefix_boundary",
        port="KV,S,C",
        layer="all",
        role="before_question",
        prefix_reuse=True,
        scorer="merak_markers_v1",
        stop_ids=sorted(tok.eos_token_ids),
        checks={},
        branches={},
        baselines=[],
        batched_diagnostics=[],
        prefill="tokenwise",
        cache_restore="testing",
    )
    refs = []
    snapshots = []
    previous = []
    for i, case in enumerate(cases):
        ids = case["ids"]
        base = generate(model, tok, model.make_cache(), ids, args.max_tokens)
        refs.append(base)
        report["baselines"].append({**base[0], **classify(base[0])})
        full = advance(model, model.make_cache(), ids, True)
        cache = model.make_cache()
        advance(model, cache, ids[:k], True)
        split = advance(model, cache, ids[k:], True)
        report["batched_diagnostics"].append(
            {
                "first_logits_delta": delta(full, split),
                "same_argmax": mx.argmax(full).item() == mx.argmax(split).item(),
            }
        )
        for cut in (k - 5, k):
            cache = model.make_cache()
            last = advance(model, cache, ids[:cut])
            if cut == k:
                snapshots.append(cache)
                previous.append((last, mx.array(last)))
            result = generate(model, tok, deepcopy(cache), ids[cut:], args.max_tokens)
            check(report, f"split_{i}_{cut}", result, base)
    report["layout"] = layout(snapshots[0], k)
    suffix = cases[0]["ids"][k:]
    for i in (0, 1):
        r, d = snapshots[i], snapshots[1 - i]
        for mask in ("000", "111", *MASKS[1:-1]):
            key = f"{i}_{mask}"
            cache = restore(r, d, mask, k)
            actual = generate(model, tok, cache, suffix, args.max_tokens)
            row = actual[0]
            report["branches"][key] = {**row, **classify(row)}
            if mask in ("000", "111"):
                check(report, key, actual, refs[i if mask == "000" else 1 - i])
            print(key, row["stop"], row["answer"], flush=True)
        check(
            report,
            f"restore_{i}",
            generate(model, tok, restore(r, d, "000", k), suffix, args.max_tokens),
            refs[i],
        )
    if any(delta(x, y) != 0 for x, y in previous):
        raise RuntimeError("Prefix logits mutated")
    report["checks"]["past_logits"] = {"passed": True}
    report["cache_restore"] = "verified_tokenwise"
    report["peak_bytes"] = mx.get_peak_memory()
