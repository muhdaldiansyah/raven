# V6.0.1 · Reusing the chat prefix across routes

The [initial investigation](investigation.md) traced switching costs to cold prefill. A fixed six-tool profile helped some transitions but exposed irrelevant tools and slowed other operations. Production retains V6's selective tool scopes, registry dispatch, explicit approvals and one local server. No retained per-route states, extra classification, disk cache or extra model.

## Changes

* On the default conversation runtime, a missing JSON signature uses the temporary reference mechanism before the current question. This keeps the system prefix stable, fits the note against the actual budget and preserves the original question in history. Existing private context takes precedence. Other templates retain the old format note.
* A closed instruction can skip generation entirely. The existing contract executor now recognizes more single-value text reads. In confirmation mode it can propose creation of a new local text file with a quoted literal or a short, explicitly exact phrase. For unquoted phrases the sentence-ending period is punctuation. Quote text to preserve a trailing period. Overwrites are excluded. Inspect the preview before approving.
* A copy to a named new text file can use the immediately preceding committed single-value read from the same conversation. It copies the historical value without rereading a potentially changed source. The destination comes from the current instruction. Denied, ambiguous, multiline and unrelated answers cannot provide this shortcut.
* For an explicit local Python script and a short success acknowledgement, use the existing command and receipt path. Approval is mandatory. A successful exit alone does not establish functional correctness. Failure, clipped output or nonfinite results suppress the shortcut acknowledgement.
* Open-ended work still uses the scoped model loop. Cached prefixes contain no permissions. The model's view is never expanded to increase cache hits.

## Locked 64-case comparison

Baseline [e4a6991](../adaptive-routing-v6/README.md) and the first V6.0.1 run used the same task order, caps, synthetic approval policy and scoring. The M2 Air 16 GB ran Qwen3.5-4B 4-bit MLX under Kapitsa 0.2.45, MTP 4, thinking off, 32K, seed 271828, temperature zero. Reset dialogue and temporary files per case. One warmed server per block. Timing includes each foreground turn and its tool calls. Exclude startup, offline grading, human interaction and idle preparation.

| Panel | Passed both | Semantic both | Shape both | Seconds V6 → V6.0.1 | Calls | Input | Correct/min |
|---|---:|---:|---:|---:|---:|---:|---:|
| Historical | 17/26 | 17 | 24 | 33.46 → 31.76 | 24 → 24 | 6329 → 6329 | 30.49 → 32.12 |
| Transfer | 10/14 | 10 | 14 | 8.57 → 8.09 | 12 → 12 | 3815 → 3815 | 70.05 → 74.20 |
| Mixed | 23/24 | 23 | 23 | 32.10 → 8.38 | 31 → 19 | 16260 → 4798 | 42.99 → 164.72 |
| Combined | 50/64 | 50 | 61 | 74.12 → 48.22 | 67 → 55 | 26404 → 14942 | 40.47 → 62.21 |

[Scores](scores.csv) · [Aggregates](metrics.json) · [Reproduction code](../../../benchmarks/cache_prefill_v6_0_1/panel.py)

Zero changes in per-case pass, semantic, shape or scope flags. The same 14 failures remain, including XOR, multi-step reasoning and the Indonesian negative control. No additional unrelated proposal or successful out-of-scope effect was observed. This is a development panel already used to identify costly patterns. Timing differences on the two unchanged panels can reflect run variance.

### Attribution and limits

The four target cases consumed 18.048 seconds in V6 and 0.070 seconds here. Create, read, receipt and follow took 4.7, 2.4, 57.6 and 5.7 ms respectively with five actual tool events, automated approval and zero model calls. Model TTFT is **undefined** for these tasks. They avoid the cold prefix rather than making cold model calls sub-second. The separate inspect case also ran deterministically. All six mixed-panel file or process operations were still executed on temporary fixtures.

Three JSON cases kept 3/3 and 109 output tokens. Their combined time fell from 5.46 to 2.26 seconds despite input increasing from 809 to 817 tokens. Each reused 217 tokens according to Kapitsa. For the whole mixed panel 4191 of 4798 tokens were cached, leaving 607 uncached. Prefill took 3.579 seconds, decode 4.664 seconds and reported queue time was zero. V6 lacked full engine counters. The speedup combines inference avoidance, prefix reuse and ordinary timing variation.

The first run recorded 69 turns, 55 inference requests plus one warmup, seven tool events and no monitor gaps or drops. No swap-out pages, nominal thermal state and normal pressure. Peak sampled combined process RSS was 2629 MiB, excluding some unified memory allocations.

### Final replication

After tightening the exclusion of open-ended quantity requests and consolidating benchmark counters, reran all 64 cases on 0533674. [Repeat scores](repeat/scores.csv) and [metrics](repeat/metrics.json) reproduce every per-case outcome, route, call count, token total and cache count. Times were 36.19, 9.17 and 9.04 seconds (28.19, 65.44 and 152.60 correct/min). The first two panels were slower than V6 in this run. Mixed time still fell 71.8%. Total time was 54.40 seconds or 55.15 correct/min. The same four operations took 4.7, 2.4, 66.8 and 6.6 ms. No swap-outs, peak sampled RSS 2679 MiB, pressure normal and thermals nominal. The two runs provide a repeatability check, not a confidence interval.

Local regression ran 948 tests with 18 skips and no failures. All 20 V5 fault controls and five attribution scoring tests passed. The integrated monitor reported no gaps or producer drops in either full run.

### Model-mediated controls

Seven additional tasks used rephrased requests requiring model calls, including a read followed by a write. [Both conditions](variants.jsonl) passed all seven. Production scopes took 20.05 seconds with 16.48 seconds prefill. Removing list and search tools experimentally took 19.23 seconds with 15.45 seconds prefill. The command case worsened from 2.37 to 2.80 seconds to first event. Retain existing discovery tools. Uncached transitions in these controls still took roughly 2–3 seconds to first event. This small fixed-order experiment is separate from the 64 scored tasks.

## Reproduction

Use the installed lab environment and close other inference sessions. The raw log includes generated text and local telemetry. Keep it private. Only the reduced tables and allowlisted synthetic counters belong in version control. The historical probe in the investigation uses commit e791b5c.

```sh
set -e
umask 077
export HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p runs
out=$(mktemp -d "$PWD/runs/v601.XXXXXX")
P="$HOME/tarsier/.venv/bin/python"
M=benchmarks.cache_prefill_v6_0_1
"$P" -m "$M.panel" "$out/local.jsonl"
python3 -S -m "$M.panel" "$out/local.jsonl" "$out/tables"
"$P" -m "$M.probe" variant narrow > "$out/controls.jsonl"
python3 -S -B -m unittest discover -s tests
python3 -S -B -m benchmarks.execution_v5.panel faults
```
