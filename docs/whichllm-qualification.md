# Phase 01 — WhichLLM qualification

Status: SOURCE_REVIEW_COMPLETE; live CLI qualification pending. No new Raven runtime dependency.

## Pin and evidence

Candidate: whichllm 0.6.10 (released 2026-12-07), MIT, Python >=3.11. Pin the provider version for this experiment, not its mutable daily model index or all transitive dependencies. Source: https://github.com/Andyyyy64/whichllm/tree/v0.6.10

Reviewed release files:
- pyproject.toml: Python and dependency declarations; six direct dependencies (typer, rich, httpx, psutil, dbgpu[fuzz], nvidia-ml-py).
- docs/cli.md and src/whichllm/cli.py: machine-readable hardware and recommendation commands, context length, RAM budget and speed filters.
- src/whichllm/output/json_output.py: actual serialized hardware, model, evidence, recipe and data fields.
- src/whichllm/engine/recipe.py: placement-specific commands and non-llama.cpp engines. A provider recipe is data, not permission to execute.

## Probe

Run with Python 3.12 in an isolated qualification environment, installing only the pinned package and its dependencies. No changes to Raven install.py/run.py or user model files.

Commands: hardware --json; recommendations with --json --context-length 8192 --top 30 --ram-budget available --speed any/usable/fast. Explicit --cpu-only on the Linux and Windows CI runners; macOS uses detected hardware. Run via python -m whichllm. No run, bench, report, snippet, or live mode. Index retrieval still requires network access on cold start; the probe requires index provenance rather than accepting live fallback as success. No generated command is executed. Do not send HF credentials.

The initial three-platform workflow failed before starting any jobs; the reason was not exposed by the available API. Retry on Linux first, with macOS and Windows checks still pending. The workflow checks installation, JSON stdout, hardware fields, typed model fields, reported quality and speed thresholds, and presence of prebuilt index provenance. It prints bounded summaries of candidate rows, not the provider's local paths or recipes. Zero fast/usable rows are legitimate, not fabricated. A successful probe establishes the CLI contract on that runner only.

## Integration decisions

- Fast: use 30 tok/s as the initial floor; Best Quality: 8 tok/s as initial floor. Provider results are quality-ranked, so a top-30 search is not exhaustive and the fastest model outside that subset may be missed.
- Quality score is provider-specific, not Artificial Analysis Intelligence Index. Keep benchmark source, confidence, basis and index build date. Unknown quality must not become a made-up score.
- Speed estimates depend on backend and placement; Raven's existing llama-server startup does not reproduce arbitrary provider recipes. Require a compatible single-file GGUF artifact, verified revision/size/hash, supported architecture/context and allowed placement before offering download/activation. Never trust model_id alone or execute shell commands from recipe. Exclude split files, special lookup-table/paged-expert packs, multi-GPU and unimplemented offload modes until separately qualified.
- Raven's Windows runtime is CPU-only; do not recommend a GPU estimate for it. Linux runner CPU-only results and CI macOS runner results do not represent the user's machine. Actual M2 16 GB, Windows i5-14500 and Python versions used by users must be tested separately.
- Provider cache behavior and network latency are external dependencies. Next phase should isolate discovery from startup, bound subprocess output while running, enforce a hard timeout and failure fallback, store only normalized versioned candidates, and never silently install or switch models. This probe is experimental and captures stdout before checking its length; it is not the production adapter.

## Exit gates

1. Pin/source review: complete.
2. Real wheel installation and CLI JSON on supported CI runners: pending.
3. Verify representative target hardware, estimate vs measured Raven performance and runtime fit: pending.
4. Production integration: not started. Partial qualification is acceptable; no claim of full compatibility without actual evidence.
