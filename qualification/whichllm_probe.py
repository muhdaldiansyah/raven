"""Phase 01 only: inspect the pinned WhichLLM CLI, never execute its recipes."""
from importlib.metadata import version
import json
import math
import os
import subprocess
import sys
import time

VERSION = "0.6.10"
MAX_OUTPUT = 2 * 1024 * 1024
CONTEXT = 8192
TOP = 30


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def invoke(*args):
    env = dict(os.environ)
    for key in ("HF_TOKEN", "HF_ENDPOINT", "WHICHLLM_HF_TOKEN_TO_ENDPOINT", "WHICHLLM_INDEX_URL"):
        env.pop(key, None)
    env.update({"NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"})
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-m", "whichllm", *args],
        env=env, capture_output=True, timeout=120,
    )
    require(result.returncode == 0, f"WhichLLM exited {result.returncode}: {result.stderr[-2000:].decode('utf-8', 'replace')}")
    require(len(result.stdout) <= MAX_OUTPUT, "JSON exceeded qualification limit")
    doc = json.loads(result.stdout.decode("utf-8"), parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    require(isinstance(doc, dict), "Expected JSON object")
    return doc, round(time.monotonic() - started, 2)


def hardware_summary(doc):
    hw = doc.get("hardware")
    require(isinstance(hw, dict), "Missing hardware object")
    require(isinstance(hw.get("cpu"), str) and bool(hw["cpu"]), "Missing CPU name")
    require(type(hw.get("ram_bytes")) is int and hw["ram_bytes"] > 0, "Invalid RAM size")
    require(isinstance(hw.get("gpus"), list), "Missing GPU list")
    return {"cpu": hw["cpu"], "ram_bytes": hw["ram_bytes"], "gpu_names": [g.get("name") for g in hw["gpus"]], "os": hw.get("os")}


def inspect_ranking(doc, speed_floor):
    hardware_summary(doc)
    rows = doc.get("models")
    require(isinstance(rows, list) and len(rows) <= TOP, "Invalid models list")
    data = doc.get("data")
    require(isinstance(data, dict) and data.get("source") in ("index", "live"), "Missing index provenance")
    eligible = []
    fields = ("model_id", "artifact_repo_id", "artifact_filename", "quant_type",
              "file_size_bytes", "vram_required_bytes", "vram_available_bytes",
              "estimated_tok_per_sec", "speed_confidence", "speed_range_tok_per_sec",
              "quality_score", "benchmark_source", "benchmark_confidence",
              "benchmark_status", "benchmark_basis", "fit_type", "engine", "engines",
              "context_length", "max_context_tokens", "placement", "recipe", "can_run")
    for row in rows:
        require(isinstance(row, dict) and all(f in row for f in fields), "Missing ranking fields")
        require(isinstance(row["model_id"], str) and bool(row["model_id"]), "Invalid model ID")
        speed = row["estimated_tok_per_sec"]
        require(speed is None or (finite_number(speed) and speed >= 0), "Invalid speed estimate")
        if speed_floor:
            require(finite_number(speed) and speed >= speed_floor, "Named speed filter violated")
        require(finite_number(row["quality_score"]), "Invalid quality score")
        require(type(row["can_run"]) is bool, "Invalid fit flag")
        # This is only an observable candidate count, NOT runtime compatibility.
        filename = row["artifact_filename"]
        if (row["can_run"] and row["artifact_repo_id"] and isinstance(filename, str)
                and filename.lower().endswith(".gguf") and row["quant_type"]
                and type(row["file_size_bytes"]) is int and row["file_size_bytes"] > 0):
            eligible.append({"id": row["model_id"], "artifact_repo_id": row["artifact_repo_id"],
                             "artifact_filename": filename, "quant": row["quant_type"],
                             "speed": speed, "quality": row["quality_score"],
                             "engine": row["engine"], "fit_type": row["fit_type"],
                             "max_context_tokens": row["max_context_tokens"],
                             "benchmark_source": row["benchmark_source"]})
    return {"rows": len(rows), "gguf_metadata_rows": len(eligible), "examples": eligible[:3],
            "source": data["source"], "built_at": data.get("built_at"),
            "benchmark_sources": data.get("benchmark_sources")}


def main():
    require(version("whichllm") == VERSION, "Unexpected installed WhichLLM version")
    mode = ("--cpu-only",) if sys.platform != "darwin" else ()
    hardware, elapsed = invoke("hardware", "--json", *mode)
    print(json.dumps({"version": VERSION, "hardware": hardware_summary(hardware), "seconds": elapsed}, ensure_ascii=True), flush=True)
    for name, floor in (("any", 0), ("usable", 8), ("fast", 30)):
        doc, elapsed = invoke("--json", "--context-length", str(CONTEXT), "--top", str(TOP),
                              "--ram-budget", "available", "--speed", name, *mode)
        summary = inspect_ranking(doc, floor)
        print(json.dumps({"profile": name, "seconds": elapsed, **summary}, ensure_ascii=True), flush=True)
        if name == "any":
            require(summary["rows"] > 0, "No baseline candidates on this runner")
        require(summary["source"] == "index", "Prebuilt index path not verified")
    print("WHICHLLM CLI CONTRACT PASS")


if __name__ == "__main__":
    main()
