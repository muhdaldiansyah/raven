# Migration validation · 21 December 2026

MacBook Air M2, 16 GiB, macOS, Python 3.15.2 for Raven, 3.12.16 for the MLX lab. Compare local Raven 01adefc with the integrated dispatcher using the same Qwen3.5-4B affine 4-bit checkpoint, Kapitsa 0.2.45, MTP 4, 32,768 context, one slot, thinking off. The initial attempt on an existing server ended when the session closed. Both reported runs started a fresh managed server.

| Measurement | Before | Integrated |
| --- | ---: | ---: |
| CLI help, ms | 37.76 | 38.21 |
| Interpreter plus import raven.cli, ms | 22.82 | 24.00 |
| Interpreter plus import raven.app, ms | 150.24 | 149.18 |
| Peak app import RSS, MiB | 41.28 | 41.28 |
| Managed server ready, s | 3.39 | 3.30 |
| First visible chunk, ms | 61.68 | 62.62 |
| Fixed stream duration, ms | 391.66 | 395.88 |
| Decode, tokens/s | 88.90 | 88.12 |
| Simple foreground chat, ms | 197.53 | 188.87 |
| Mixed foreground task, ms | 188.96 | 185.55 |
| Mixed task with observer, ms | 176.55 | 173.77 |
| Parent process peak RSS, MiB | 43.69 | 44.05 |
| Peak sampled parent plus server, KiB, off | 2,569,824 | 2,546,704 |
| Observer RSS at end of panel, KiB | 21,152 | 19,664 |
| Parent CPU seconds off / observed | 0.251 / 0.250 | 0.238 / 0.241 |
| System swap used after panel, MiB | 2,058.62 | 2,042.62 |
| Added required packages | 0 | 0 |

Help and import figures are medians of 21 independent `python3 -S -B` launches, including interpreter startup. Server readiness is one sample per revision after imports. Stream medians use ten timed calls after one warmup, greedy, 32-token limit, “List the numbers from 1 to 10, comma separated. Nothing else.” All answers matched. Off-stream duration changed +1.1%, TTFT +1.5%. Attached stream TTFT was 62.27 and 56.91 ms respectively. Decode was 89.29 and 95.28 tokens/s.

`python3 -S -B run.py evaluate profile runs/profile-01` runs the two foreground arms with six synthetic tasks repeated five times. Both revisions passed 30/30 in each arm with 20 inference requests and five tool starts, zero observed drops and no gaps. The baseline used the external Tarsier launcher. The same foreground harness now uses Raven. The observed parent CPU difference on the integrated run was about 2.4 ms over 30 turns. Faster second-arm timings may reflect cache reuse or hardware variability. The order was fixed. These samples meet the ordinary latency target but do not establish a sustained upper bound. RSS omits some unified GPU allocations. Two swap samples cannot establish long-term pressure.

## Regression evidence

| Check | Result |
| --- | --- |
| `python3 -S -B -m unittest discover -s tests` | Baseline 922 tests, integrated 927, both OK with 18 skipped. Integrated also passed with site packages enabled, same skips. Includes raw XML rejection and retry, source constraints, authorization, V5 evidence and real socket replay. |
| `python3 run.py evaluate v3`, `v4`, `v5` | 11/11, 24/24, 20/20 controlled criteria. V4 table validation passed. |
| `python3 run.py evaluate v5-live` | 12/12, including six follow-ups on successful and failed execution. |
| `TARSIER_MODEL="$PWD/models/kapitsa/models/qwen3.5-4b-4bit" "$P" -B -m pytest -q tests/optional` | 110 passed, including 48 observer tests, activation patch rollback and 16 hybrid branches. Requires optional pytest and exclusive access to the model. |
| Synthetic sensitive trace in a temporary home | Raven and original Tarsier JSON reports matched. Inspect, diagnose and event replay succeeded. MLX captured one probe hit and agreed on one retokenized answer token. Fidelity remains partial. |
| WriteSAE probe and validation | Five archived CPU oracle inputs matched all top 32 indices. Maximum absolute reconstruction difference 2.98e-8. No reconversion or training. |
| Tetra | Both frozen evaluator hashes matched. Sandbox, reference, orientation and paired metric checks passed. Split audit reserved 60 tasks. S₀ A returned zero maximum logit delta for sham and rollback, checkpoint files unchanged. |
| Preservation | Source manifests verified for 27 WriteSAE and 66 Tetra V2 files. All three Git bundles verified. |

No full retraining, protected validation campaign, cross-runtime neural equivalence, live Windows inference, llama.cpp speed comparison or long-duration thermal study was attempted. GitHub job results are recorded on the pull request.
