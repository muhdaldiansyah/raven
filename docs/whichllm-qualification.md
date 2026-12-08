# Phase 01 — WhichLLM qualification

Status: LINUX_CLI_QUALIFIED_WITH_EXTERNAL_BLOCKERS. No new Raven runtime dependency.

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

The initial dedicated workflows failed before creating jobs. The existing regression runner was used for a temporary, branch-scoped test. Wheel-only installation failed because dbgpu publishes a source distribution. A second attempt succeeded with WhichLLM 0.6.10 and dbgpu[fuzz] 2025.12 pinned, allowing a source build only for dbgpu. This is qualification evidence, not approval of arbitrary source builds in production. The temporary network-dependent test is removed after the experiment; the ordinary regression suite remains offline after dependency setup.

Reproduce in a disposable Python 3.12 environment:

```sh
python3 -m venv /tmp/raven-whichllm-probe
/tmp/raven-whichllm-probe/bin/python -m pip --isolated install --only-binary=:all: --no-binary=dbgpu --index-url https://pypi.org/simple whichllm==0.6.10 'dbgpu[fuzz]==2025.12'
/tmp/raven-whichllm-probe/bin/python -B qualification/whichllm_probe.py
```

On Windows use the corresponding venv Scripts/python.exe. The probe checks JSON types, hardware, speed floors and index provenance, not runtime compatibility.

## Observed results (2026-12-08)

Run: https://github.com/muhdaldiansyah/raven/actions/runs/48055358552 ; commit 9697a5d; 83/83 tests passed in 17.620 seconds, including the real provider test. Python 3.12 Linux, AMD EPYC 9V74, 16,759,422,976 RAM bytes, CPU-only. Index built 2026-12-07T13:32:48Z.

| Query | Rows | GGUF metadata rows | Seconds |
| --- | ---: | ---: | ---: |
| hardware | — | — | 1.02 |
| any | 30 | 23 | 1.46 |
| usable | 30 | 24 | 0.91 |
| fast | 4 | 4 | 0.70 |

The fast set included a split GGUF artifact (00001-of-00002); metadata presence is not compatibility. Observed recommendations include base-model benchmark evidence and direct evidence. Neither the speed numbers nor quality score are live model benchmarks. Index metadata includes several benchmark sources and scale versions. Preserve provenance and do not label the composite score as a raw AA score. Actual target hardware, model architecture compatibility and download integrity remain unqualified.

## Integration decisions

- Fast: use 30 tok/s as the initial floor; Best Quality: 8 tok/s as initial floor. Provider results are quality-ranked, so a top-30 search is not exhaustive and the fastest model outside that subset may be missed.
- Quality score is provider-specific, not Artificial Analysis Intelligence Index. Keep benchmark source, confidence, basis and index build date. Unknown quality must not become a made-up score.
- Speed estimates depend on backend and placement; Raven's existing llama-server startup does not reproduce arbitrary provider recipes. Require a compatible single-file GGUF artifact, verified revision/size/hash, supported architecture/context and allowed placement before offering download/activation. Never trust model_id alone or execute shell commands from recipe. Exclude split files, special lookup-table/paged-expert packs, multi-GPU and unimplemented offload modes until separately qualified.
- Raven's Windows runtime is CPU-only; do not recommend a GPU estimate for it. Linux runner CPU-only results and CI macOS runner results do not represent the user's machine. Actual M2 16 GB, Windows i5-14500 and Python versions used by users must be tested separately.
- Provider cache behavior and network latency are external dependencies. Next phase should isolate discovery from startup, bound subprocess output while running, enforce a hard timeout and failure fallback, store only normalized versioned candidates, and never silently install or switch models. This probe is experimental and captures stdout before checking its length; it is not the production adapter.

## Exit gates

1. Pin/source review: complete.
2. Linux CPU-only CLI and JSON: PASS; macOS and Windows: pending.
3. Representative target hardware, estimate vs measured Raven performance and runtime fit: pending (external hardware blocker).
4. Production integration: not started. Partial qualification is acceptable; no claim of full compatibility without actual evidence.
