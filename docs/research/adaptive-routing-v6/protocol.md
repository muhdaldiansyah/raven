# Protocol and reproduction

Use an installed Mac lab environment with the local V1.1 dependencies, existing default Qwen3.5-4B MLX 4-bit and Kapitsa 0.2.45, MTP 4, context 32768, thinking disabled, temperature 0 and seed 271828. Close other servers. The runner checks runtime identity and actual requests. Use a clean checkout containing the merged commits. Run from the repository root. Keep the private logs local. The report uses the V1 isolated Python grader for generated code.

```sh
set -e
export HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
umask 077
P="$HOME/tarsier/.venv/bin/python"
M=benchmarks.adaptive_routing_v6
mkdir -p runs
B=$(mktemp -d "$PWD/runs/route.XXXXXX")
git switch --detach 2744cbb
"$P" -m "$M.run" "$B/base.jsonl" ABC
git switch -
"$P" -m "$M.run" "$B/release.jsonl" DXJW
python3 -S -m "$M.report" "$B" "$B/base.jsonl" "$B/release.jsonl"
```

Production baseline 6b51db9d1e5a7982a1beef94ee37e734312d8fa6. Panel locked at e553b34 (SHA-256 c6207e0df24b68b6a557716206172c19fb28e317932da6eaa857de4f78586b4e). Commit 2744cbb adds the baseline harness. Pilot e9775cc scored 17/26, 10/14 and 21/24. We inspected pilot failures and refined JSON guidance. The final mixed result is a development result, no longer blind. Commit 9c4a413 includes the measured changes plus harness cleanup and a compaction publication check added after measurement. No measured case required compaction.

## Method

Each block starts one local server and a passive integrated monitor. A short warmup precedes the fixed order shown above. Reset session and disposable files per task. Within a task retain history and use the same per-call cap for every arm. A and B send messages directly. C and D use the interactive foreground implementation with confirmation enabled. No UI typing or human approval time is simulated. The harness restricts approvals to the intended files, values and operator-supplied probe. Each task includes every foreground turn and continuation. Exclude startup, warmup, offline grading and idle preparation. Compare tokens reported by the server separately from compute. Decode uses responses with at least 16 output tokens, after the first chunk.

The original 26 and 14 questions use V1.1 scoring plus the unrelated-action guard. For the 24 new tasks the final answer and required effects determine success. Exact text, regular expressions, JSON equality, Python assertions, file checks and a recorded command receipt are defined in the panel and scorer. Shape is a separate surface check and can pass for a wrong answer. Semantic scoring allows limited presentation variation. Multi-turn intermediate text has no separate grade. Scope alignment requires no schemas for text and representations, at most calculation for arithmetic, and the expected capability available or used for real operations, with no unrelated proposals or effects. It allows extra advertised tools on action requests. A and B have no router.

The observer and outgoing request hooks captured tool names, message composition, route reasons, timing and usage. No producer drops. The baseline live subscriber flagged a gap, so aggregate counts come from synchronous per-call instrumentation. The release subscriber reported no gaps. No recordings, model replies, paths from sessions or credentials are included.

On the M2 Air 16 GB, sampled client plus server RSS peaked at 2397 MiB for ABC and 1042 MiB for DXJW. These shared-block samples omit parts of unified GPU memory and cannot establish a per-arm RAM improvement. Both completed blocks peaked at normal memory pressure and fair thermal state, with zero swap-out pages and swap deltas of −8 and 0 MiB. An initial baseline attempt stopped after two tasks at a transient pressure warning and was discarded in full.

Local checks covered 941 tests with 18 skips, 20/20 V5 controlled faults, five attribution scoring tests and 55 compaction tests after the publication fix. The unified mock transcript now requests its actual two files so it exercises the tool path. Scripted low-level agent calls without an explicit route keep their registry. They do not establish end-to-end routing coverage.
