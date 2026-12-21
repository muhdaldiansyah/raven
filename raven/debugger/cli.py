import argparse
import hashlib
import json
import os
import platform
import uuid
from importlib.metadata import version
from pathlib import Path

import mlx.core as mx
from mlx_lm import load

from .engine import CANDIDATES, ROLES, TEXT, ForcedStop, Probe, render, run


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def experiment(args, model, tok, report, folder):
    cases = report["inputs"] = {s: render(tok, s) for s in TEXT}
    report["stop_ids"] = sorted(tok.eos_token_ids)
    report["candidate_ids"] = {
        s: tok.encode(s, add_special_tokens=False) for s in CANDIDATES
    }
    records = report["records"] = {}
    checks = report["checks"] = {}

    def execute(name, side="recipient", probe=None):
        mx.reset_peak_memory()
        first, row = run(model, tok, cases[side], args.max_tokens, probe)
        records[name] = dict(row, side=side)
        if probe:
            records[name].update(position=probe.pos, layer=probe.layer)
        print(f"{name:20} {row['answer']!r}  margin={row['margin']:.6f}  {row['stop']}")
        return first

    def compare(name, logits, reference, base="recipient", full=True):
        delta = mx.max(
            mx.abs(logits.astype(mx.float32) - reference.astype(mx.float32))
        ).item()
        checks[name] = {"max_logit_delta": delta}
        if delta != 0 or (
            full
            and any(
                records[name][k] != records[base][k]
                for k in ("tokens", "stop", "scores")
            )
        ):
            raise RuntimeError(f"Failed control: {name}")
        checks[name]["passed"] = True

    r, d = cases["recipient"], cases["donor"]
    baseline = execute("recipient")
    donor = execute("donor", "donor")
    report["pair_status"] = (
        "preservation"
        if records["recipient"]["correct"] and records["donor"]["correct"]
        else "recovery_candidate"
        if records["donor"]["correct"] and not records["recipient"]["correct"]
        else "donor_failed"
    )
    if args.command == "baseline":
        return
    pos = r["positions"][args.role]
    cap = Probe(args.layer, pos)
    compare("repeat", execute("repeat"), baseline)
    compare("capture", execute("capture", probe=cap), baseline)
    mx.save_safetensors(
        str(folder / "capture.safetensors"), {"block.out": cap.captured}
    )
    if args.command == "capture":
        return
    compare(
        "self", execute("self", probe=Probe(args.layer, pos, cap.captured)), baseline
    )
    original = model.model.layers[args.layer]
    try:
        execute("abort", probe=Probe(args.layer, pos, cap.captured, abort=True))
    except ForcedStop:
        if model.model.layers[args.layer] is not original:
            raise RuntimeError("Layer not restored")
    else:
        raise RuntimeError("Forced exception missing")
    compare("rollback", execute("rollback"), baseline)
    last = len(model.model.layers) - 1
    output = Probe(last, len(d["ids"]) - 1)
    compare(
        "output_capture", execute("output_capture", "donor", output), donor, "donor"
    )
    positive = Probe(last, len(r["ids"]) - 1, output.captured)
    # Earlier cache entries still belong to the recipient.
    compare("output_patch", execute("output_patch", probe=positive), donor, full=False)
    if args.command == "patch":
        source = Probe(args.layer, d["positions"][args.role])
        compare("source", execute("source", "donor", source), donor, "donor")
        execute("patched", probe=Probe(args.layer, pos, source.captured))
        report["effect"] = records["patched"]["margin"] - records["recipient"]["margin"]
        compare("restore", execute("restore"), baseline)
        print(f"Delta margin = {report['effect']:+.6f}")


def main():
    p = argparse.ArgumentParser(description="Tarsier • Qwen3.5 MLX prefill")
    p.add_argument(
        "command",
        choices=[
            "inspect-backend",
            "baseline",
            "capture",
            "verify",
            "patch",
            "hybrid",
            "e1",
            "e2",
            "m6",
            "receiver",
            "m6-controls",
            "m7",
        ],
    )
    p.add_argument(
        "--model",
        type=Path,
        default=os.getenv("TARSIER_MODEL", str(Path(__file__).resolve().parents[2] / "models/kapitsa/models/qwen3.5-4b-4bit")),
    )
    p.add_argument("--case", choices=["neg-id-001"])
    p.add_argument("--layer", type=int)
    p.add_argument("--port", choices=["block.out"])
    p.add_argument("--role", choices=ROLES)
    p.add_argument("--max-tokens", type=int)
    p.add_argument("--dictionary", action="store_true")
    p.add_argument("--variant", choices=["combined", "language", "code"])
    p.add_argument("--refine", action="store_true")
    p.add_argument("--cross-from", type=Path)
    p.add_argument("--budget-check", type=Path)
    args = p.parse_args()
    if args.budget_check and (args.command != "m7" or args.max_tokens is not None):
        p.error("Use m7 --budget-check RUN_FOLDER with a fixed 64-token budget")
    if args.cross_from and (args.command != "e2" or args.refine):
        p.error("--cross-from requires e2 without --refine")
    if args.refine and args.command != "e2":
        p.error("--refine requires e2")
    if (args.variant or args.dictionary) and args.command != "hybrid":
        p.error("--variant and --dictionary require hybrid")
    if args.command in (
        "hybrid",
        "e1",
        "e2",
        "m6",
        "receiver",
        "m6-controls",
        "m7",
    ) and any(v is not None for v in (args.case, args.layer, args.port, args.role)):
        p.error("This experiment uses a fixed set of layers and questions")
    args.case = args.case or "neg-id-001"
    args.layer = 15 if args.layer is None else args.layer
    args.port = args.port or "block.out"
    args.role = args.role or "clause_1_end"
    args.variant = args.variant or "combined"
    if args.max_tokens is None:
        args.max_tokens = (
            40
            if args.command in ("m6", "m6-controls", "m7")
            else 24
            if args.command in ("hybrid", "e1")
            else 8
        )
    if args.budget_check:
        args.max_tokens = 64
    elif args.command == "m7" and args.max_tokens != 40:
        p.error("M7 requires 40 output tokens")
    root = args.model.expanduser().resolve()
    if not (root / "config.json").is_file() or not (root / "tokenizer.json").is_file():
        p.error("Expected a local MLX directory with config.json and tokenizer.json")
    config = json.loads((root / "config.json").read_text())
    if config["model_type"] != "qwen3_5" or not 1 <= args.max_tokens <= 64:
        p.error("Requires Qwen3.5 and 1–64 output tokens")
    os.environ["HF_HUB_OFFLINE"] = "1"
    mx.random.seed(0)
    model, tok = load(str(root), lazy=True, tokenizer_config={"local_files_only": True})
    model.eval()
    if not 0 <= args.layer < len(model.model.layers):
        p.error("Layer out of range")
    report = {
        "command": args.command,
        "model": str(root),
        "case": args.case,
        "role": args.role,
        "layer": args.layer,
        "backend": {
            k: version(k) for k in ["mlx", "mlx-lm", "transformers"]
        },
        "device": str(mx.default_device()),
        "platform": platform.platform(),
        "seed": 0,
        "thinking": False,
        "port": args.port,
        "phase": "prefill",
        "layers": len(model.model.layers),
        "cache_restore": "untested",
        "quantization": config.get("quantization"),
        "max_tokens": args.max_tokens,
        "max_input": 256,
        "scorer": "sum_logprob_no_eos_v1",
        "tolerance": 0,
        "decoding": "greedy",
        "prefix_reuse": False,
        "code": {x.name: digest(x) for x in Path(__file__).parent.glob("*.py")},
        "files": {
            x.name: digest(x)
            for pattern in ("model*.safetensors", "*.json", "*.jinja", "merges.txt")
            for x in sorted(root.glob(pattern))
        },
    }
    if args.command == "inspect-backend":
        print(json.dumps(report, indent=2))
        return
    folder = Path("runs") / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    report.update(run_id=folder.name, status="failed")
    try:
        if args.budget_check:
            from .m7 import budget_check

            budget_check(model, tok, report, args.budget_check)
        elif args.command == "m7":
            from .m7 import run_m7

            run_m7(model, tok, report, folder)
        elif args.command == "m6-controls":
            from .m6 import run_controls

            run_controls(args, model, tok, report)
        elif args.command == "receiver":
            from .receiver import run_receiver

            run_receiver(args, model, tok, report)
        elif args.command == "m6":
            from .m6 import run_m6

            run_m6(args, model, tok, report, folder)
        elif args.cross_from:
            from .e2 import cross_names

            cross_names(
                args, model, tok, report, json.loads(args.cross_from.read_text())
            )
        elif args.command == "e2":
            from .e2 import run_e2

            run_e2(args, model, tok, report)
        elif args.command == "e1":
            from .e1 import run_e1

            run_e1(args, model, tok, report, folder)
        elif args.command == "hybrid":
            from .hybrid import hybrid

            hybrid(args, model, tok, report)
        else:
            experiment(args, model, tok, report, folder)
        report["status"] = "ok"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        path = folder / "run.json"
        path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
        )
        print(path)
    if args.command == "e1":
        from .analysis import save

        save(report, folder)
    if args.command == "e2" and not args.cross_from:
        from .neg_report import render_report

        (folder / "report.md").write_text(render_report(report))
    if args.command == "m7" and not args.budget_check:
        from .m7_report import save

        save(folder)
