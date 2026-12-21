"""Offline conversion and CPU oracle, run only with the isolated interpreter."""

import hashlib
import json
import sys
from pathlib import Path

ASSETS = Path("runs/wsa-assets")
FILES = {
    "writesae/qwen4b/L12_H8/best.pt": "b90f38396fd84bad3cc72f78937446b2848023b2ec16d2a9cd7a90eea5957833",
    "writesae/qwen4b/L12_H8/config.json": "ce5d1d428220f096832b9e5b3c89b26d6fc481b538dbe877b8a205f1d2725518",
    "core/sae.py": "1dac8721715f9a8c55fab485ba0d6c4233c108e7bd8be0ac60ce30d6881256b1",
    "core/types.py": "c2448ea93d69e0a08fb338382e561f7c48ae833cc2dbeeb0e39398dbb953993c",
    "core/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
}


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def convert(run):
    import numpy as np
    import torch
    from safetensors.torch import save_file

    for f, h in FILES.items():
        require(sha(ASSETS / f) == h, f)
    sys.path.insert(0, str(ASSETS.resolve()))
    from core.sae import BilinearMatrixSAE, build_sae_from_config

    torch.set_num_threads(2)
    pt, cfg, *_ = FILES
    ck = torch.load(ASSETS / pt, map_location="cpu", weights_only=True)
    config = json.loads((ASSETS / cfg).read_text())
    require(config == ck["config"], "config")
    sd = ck["model_state_dict"]
    m = build_sae_from_config(config, state_dict=sd)
    m.load_state_dict(sd, strict=True)
    m.eval()
    require(
        isinstance(m, BilinearMatrixSAE)
        and sum(p.numel() for p in m.parameters()) == 1067008,
        "architecture",
    )
    weights = {k: v.detach().contiguous() for k, v in m.named_parameters()}
    require(
        all(
            v.dtype == torch.float32 and torch.isfinite(v).all()
            for v in weights.values()
        ),
        "dtype",
    )
    path = run / "w.safetensors"
    require(not any(p.exists() or p.is_symlink() for p in
                    (path, run / "oracle.npz", run / "checkpoint.json")), "use a fresh conversion")
    save_file(weights, path)
    rng = np.random.default_rng(42)
    matrices = [
        np.zeros((128, 128)),
        rng.normal(0, 0.01, (128, 128)),
        np.triu(np.ones((128, 128)), 3) * 0.02,
        np.outer(rng.normal(size=128), rng.normal(size=128)) * 0.01,
        np.load(run / "actual.npy"),
    ]
    x = torch.from_numpy(np.array(matrices, dtype="f"))
    with torch.no_grad():
        o = m(x)
        pre = m._encode(x)[1]
        np.savez(
            run / "oracle.npz",
            x=x.numpy(),
            y=o.reconstruction.numpy(),
            c=o.coefficients.numpy(),
            top=torch.topk(pre, 32).indices.numpy(),
            pre=pre.numpy(),
        )
    (run / "checkpoint.json").write_text(
        json.dumps(
            {
                "config": config,
                "hashes": FILES,
                "converted": sha(path),
                "torch": torch.__version__,
                "val_mse": float(ck["val_mse"]),
                "step": ck["step"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    convert(Path(sys.argv[1]))
