"""Separate exploratory follow-up on dev failures. Never used for model selection."""

import mlx.core as mx
import numpy as np

from .lab import PROMPTS, dump, generate, read, render, setup
from .train import ce


def main():
    env = setup("feedback")
    root, path, db, split, m, t, w, guard, end = env
    original = read(root / "E/rows.jsonl")
    answers = []
    for x in original:
        if x["style"] not in ("code", "body") or x["normalized"] == "pass":
            continue
        PROMPTS["feedback"] = (
            "Fix this previous Python answer. The test status was "
            + x["normalized"]
            + ". Return only the corrected complete function, no markdown or explanation.\nPrevious answer:\n"
            + x["completion"]
            + "\nSpecification:\n"
        )
        y = generate(env, x["id"], "feedback")
        answers.append(
            dict(
                id=x["id"],
                style=x["style"],
                normalized=x["normalized"],
                assisted=y["normalized"],
                total_s=x["seconds"] + y["seconds"],
            )
        )
    dump(path / "assisted.json", answers)
    # Additional diagnostic on a miss and a success, no parameter selection.
    # Whole tokenization of verified reference prevents a split inside an indented token.
    diagnostics = []
    m.layers[30].linear_attn.train(True)
    try:
        for key in ("101", "115"):
            p = db[key]
            prefix = render(t, p, "code")
            body = t.encode(p["canonical_solution"], add_special_tokens=False)
            n = next(i for i, tok in enumerate(body) if "return" in t.decode([tok]))
            pair = mx.array([prefix + body[:n]]), mx.array(body[n : n + 1])

            def loss(params):
                return ce(m, {30: list(range(32))}, params, pair)

            v, g = mx.value_and_grad(loss)({"30": mx.zeros((32, 128, 128))})
            diagnostics.append(
                dict(
                    id=key,
                    ce=v.item(),
                    norms=np.linalg.norm(
                        np.asarray(g["30"]).reshape(32, -1), axis=1
                    ).tolist(),
                    health=guard.check(True),
                )
            )
    finally:
        m.layers[30].linear_attn.eval()
    dump(path / "diagnostic.json", diagnostics)
    end()


if __name__ == "__main__":
    main()
