"""Check the memory portion of a saved observation; this cannot authorize a launch."""
import argparse
import json
from pathlib import Path

GIB = 1024 ** 3
MIB = 1024 ** 2
RESERVE_GIB = {"kapitsa": 4, "bigmoe": 6}


def evaluate(samples, candidate):
    if candidate not in RESERVE_GIB:
        return {"memory_check_passed": False, "reason": "No evidence-backed runtime reserve"}
    if len(samples) < 2 or samples[-1]["elapsed_seconds"] - samples[0]["elapsed_seconds"] < 60:
        return {"memory_check_passed": False, "reason": "Observation shorter than 60 seconds"}
    if any(b["elapsed_seconds"] <= a["elapsed_seconds"] or b["elapsed_seconds"] - a["elapsed_seconds"] > 2
           for a, b in zip(samples, samples[1:])):
        return {"memory_check_passed": False, "reason": "Observation has invalid or missing samples"}
    if any(x["pressure"] != 1 or x["model_processes"] or x["model_ports_open"] for x in samples):
        return {"memory_check_passed": False, "reason": "Pressure or model isolation failed"}
    if any(len({x[k] for x in samples}) != 1 for k in ("swap_mib", "swapouts")):
        return {"memory_check_passed": False, "reason": "Swap or swapouts changed"}
    for field, limit in (("compressor_bytes", 64 * MIB), ("native_bytes", 512 * MIB)):
        values = [x[field] for x in samples]
        if max(values) - min(values) >= limit:
            return {"memory_check_passed": False, "reason": f"{field} spread exceeds limit"}
    maximum = max(x["native_bytes"] for x in samples)
    projected = maximum + (RESERVE_GIB[candidate] + 1) * GIB
    return {"memory_check_passed": projected <= 13 * GIB, "maximum_native_bytes": maximum,
            "projected_bytes": projected, "reason": "within estimated budget" if projected <= 13 * GIB
            else "estimated footprint plus margin exceeds 13 GiB"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("samples", type=Path)
    parser.add_argument("candidate")
    args = parser.parse_args()
    try:
        samples = [json.loads(line) for line in args.samples.read_text().splitlines() if line.strip()]
        result = evaluate(samples, args.candidate)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"memory_check_passed": False, "reason": f"invalid observation: {exc}"}
    result["launch_authorized"] = False
    result["remaining_checks"] = "Verify AC, full model isolation, asset integrity, live guard and fresh observation independently."
    print(json.dumps(result, indent=2))
    return 0 if result["memory_check_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
