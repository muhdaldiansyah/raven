"""One in-memory SGD update on one head. Never save parameters."""

import math

import mlx.core as mx
from mlx.utils import tree_flatten

from s0 import norm, require


def smoke(lab):
    model = lab.model
    model.freeze()
    require(not tree_flatten(model.trainable_parameters()), "model not frozen")

    def refs():
        return {k: id(x) for k, x in tree_flatten(model.parameters())}

    before = refs()
    ids = lab.tok.encode("1, 2, 3, 4", add_special_tokens=False)
    x = mx.array([ids[:-1]])
    layer = model.layers[30].linear_attn
    layer.train(True)  # Select the ops recurrence at layer 30 only.

    def loss(head):
        cache = model.make_cache()
        cache[30][1] = mx.concatenate([head, mx.zeros((1, 31, 128, 128))], axis=1)
        logits = model(x, cache=cache)[0, -1].astype(mx.float32)
        return mx.logsumexp(logits) - logits[ids[-1]]

    try:
        head = mx.zeros((1, 1, 128, 128))
        initial, grad = mx.value_and_grad(loss)(head)
        mx.eval(initial, grad)
        magnitude = norm(grad).item()
        require(0 < magnitude < math.inf, "gradient")
        updated = head - 0.01 * grad
        final = loss(updated).item()
        require(
            math.isfinite(final)
            and norm(updated - head).item() > 0
            and refs() == before,
            "update",
        )
        return dict(
            layer=30,
            head=0,
            shape=head.shape,
            input_ids=ids,
            lr=0.01,
            loss_before=initial.item(),
            loss_after=final,
            gradient_norm=magnitude,
            delta_norm=norm(updated - head).item(),
            base_frozen=True,
            base_arrays_same=True,
            health=lab.monitor.check(True),
        )
    finally:
        layer.eval()
