# Raven Model Evaluation V1

**Keep Qwen3.5-4B on Kapitsa with MTP depth 4 for this 16 GiB M2.** It matched standalone Qwen on every pass/fail outcome and finished the scored work in 45% of the time. It completed 38 times as many correct tasks per minute as the experimental file-backed Nemotron path. This comparison applies to these local checkpoints, prompts and runtimes. It cannot isolate the effect of model architecture.

The stock Nemotron load reached critical pressure before a first answer. The system used about 3.43 GiB more swap immediately after stopping it than before the attempt. All completed Nemotron results below use read-only paging of selected expert weights. The extra work changes latency. Eight projection comparisons were exact, but whole-model equivalence is unverified. No production model, registration, dependency or default was changed.

[Protocol, hardware and reproduction](protocol.md) · [Per-task results](scores.csv) · [Aggregate measurements](metrics.json) · [Benchmark source](../../../benchmarks/model_evaluation_v1/)

## One unassisted pass on 21 December 2026

Each configuration made 26 scored calls without thinking. The 3,520-token total output allowance was split into identical task-specific caps. Grading time counts toward wall time and correct tasks per minute. Latency is per request before grading. Short answers dominate the median. Pooled decode covers longer outputs including repetitive code.

| Measure | Qwen MLX | Qwen Kapitsa | Nemotron paged MLX |
| --- | ---: | ---: | ---: |
| Passed | 12/26 | 12/26 | 7/26 |
| Correct/min | 11.45 | 25.48 | 0.67 |
| Total seconds | 62.86 | 28.25 | 628.79 |
| Load seconds | 2.36 | 7.55 | 3.61 |
| Median TTFT seconds | 0.391 | 0.249 | 8.241 |
| Median response seconds | 0.538 | 0.456 | 14.488 |
| Median input tokens / TTFT | 114.67 | 172.48 | 5.59 |
| Decode tokens/s | 32.19 | 81.95 | 4.12 |
| Input / output tokens | 1,196 / 1,701 | 1,196 / 1,694 | 1,350 / 1,656 |
| At output limit | 4 | 4 | 4 |
| Peak sampled RSS MiB | 1,369 | 2,616 | 7,752 |
| Peak MLX allocator MiB | 2,522 | unavailable | 1,666 |
| System swap start → end MiB | 2,462 → 2,446 | 2,446 → 2,446 | 2,886 → 2,462 |
| Maximum pressure / thermal state | normal / nominal | normal / fair | normal / nominal |

All three scored processes saw zero new system swapout pages. Nemotron's resource window includes its thinking subset. RSS and MLX measure different overlapping allocations. In particular, the small MLX peak on the paged path excludes the file mappings. Load times include server startup for Kapitsa and omit deferred expert reads for Nemotron. Neither figure predicts first-answer latency alone.

| Strict functional or output contract | Qwen MLX | Qwen Kapitsa | Nemotron paged MLX |
| --- | ---: | ---: | ---: |
| Indonesian / English | 1/2 + 2/2 | 1/2 + 2/2 | 0/2 + 0/2 |
| Logic and conditionals | 2/4 | 2/4 | 2/4 |
| Arithmetic and mathematics | 0/4 | 0/4 | 0/4 |
| Multi-step transformations | 0/2 | 0/2 | 0/2 |
| Evidence and uncertainty | 3/3 | 3/3 | 2/3 |
| One JSON tool object | 1/4 | 1/4 | 0/4 |
| Python implementation | 2/2 | 2/2 | 1/2 |
| Python repair | 1/2 | 1/2 | 2/2 |
| Train XOR without imports | 0/1 | 0/1 | 0/1 |

Qwen alone passed the second-largest distinct integer task. Nemotron alone repaired the mutable default while preserving the supplied list. Neither demonstrated working XOR training. Both Qwen outputs hit 1,024 tokens with invalid syntax. Nemotron failed at runtime with an uninitialized loop variable. A single repair advantage on two examples does not justify automatic routing.

Strict scores combine understanding and output discipline. For example, punctuation after the right Indonesian name cost Nemotron a point. Removing a single Markdown fence after the fact recovered 4/4 correct tool objects for both Qwen paths and 3/4 for Nemotron. This sensitivity check leaves the original scores unchanged. Arithmetic failures include actual wrong values and unfinished explanations. Continue to verify results independently.

### Selective thinking

On logic3, math3, step1 and debug2, Nemotron without thinking passed only debug2. With thinking enabled all four attempts exhausted their original budgets, spending 448 generated tokens in 187.93 seconds without a completed final answer. This tests whether thinking fits a short response budget. Longer reasoning was outside the test.

## Hardware probes

The first paged load took 3.44 s. The 20-token opening request took 11.96 s to first token and 12.17 s overall. RSS peaked at 8,338 MiB. The system recorded 4,379 swapout pages even though used swap fell. The second probe loaded in 0.80 s with warm files, reached 7,692 MiB sampled RSS and saw no new swapouts. Both had normal pressure and nominal thermal readings. The larger advertised context is unqualified. Stop at these short tests on this machine.

| Standalone MLX probe | Qwen input tokens | Qwen TTFT / total s | Nemotron input tokens | Nemotron TTFT / total s |
| --- | ---: | ---: | ---: | ---: |
| OK | 16 | 0.196 / 0.247 | 20 | 5.806 / 5.967 |
| Count, 64 generated | 30 | 0.239 / 2.319 | 34 | 5.985 / 17.354 |
| Key, 128 padding | 159 | 0.902 / 1.108 | 163 | 7.873 / 8.925 |
| Key, 256 padding | 287 | 1.607 / 1.837 | 291 | 5.021 / 5.550 |
| Key, 512 padding | 543 | 2.933 / 3.156 | 547 | 7.289 / 7.957 |

Both recovered all three keys. On the count test MLX reported 126.37 and 5.68 prompt tokens/s respectively, with 30.29 and 5.54 measured decode tokens/s. Warm file pages and varying expert choices can affect timing. The non-monotonic timings do not show that longer input is faster.

## Raven compatibility

| Monitored pass | Qwen MLX | Qwen Kapitsa | Nemotron paged MLX |
| --- | ---: | ---: | ---: |
| Same six prompts raw → Raven | 3 → 3 | 3 → 3 | 1 → 1 |
| Raven read and copy without inference | 2/2 | 2/2 | 2/2 |
| Eight turns, correct / seconds | 5 / 6.36 | 5 / 3.21 | 3 / 164.68 |
| Eight turns, correct/min | 47.18 | 93.59 | 1.09 |
| Eight turns, calls, input / output | 6, 851 / 19 | 6, 851 / 18 | 6, 855 / 49 |
| Four separate schema proposals | 4/4 | 4/4 | 1/4 |
| Schema proposal total seconds | 23.71 | 4.74 | 778.43 |
| All ten calls, generated tokens | 195 | 194 | 240 |
| Peak sampled RSS MiB during pass | 976 | 2,631 | 8,923 |

Each metadata monitor observed eight turns, ten inference calls, three tool operations and zero drops or gaps. Six calls answered the shared prompts. The other four produced tool proposals without execution. Only the calculation passed for Nemotron. This measures the combination of template, generation and parser. The two file tasks credit Raven's verified deterministic path. Rates for this shorter mix cannot be compared directly to the 26-task panel.

The monitored Nemotron process completed in 948 s at normal pressure and at most fair thermal state. System swap usage fell from 2,446 to 2,201 MiB with 3,996 new swapout pages (62.44 MiB) and no sustained swap trigger. Neither monitored Qwen run recorded new swapouts. Sustained production use, long context and live model switching remain unqualified.

With each previous process already stopped, launching the next process to its ready signal took 7.73 s for Qwen MLX → Kapitsa, 4.32 s for Kapitsa → paged Nemotron, 3.75 s for paged Nemotron → Qwen MLX and 3.45 s for a repeat Qwen MLX → Kapitsa. These timings exclude previous teardown and first generation. The MLX adapter exists only in the benchmark. There is no production Nemotron switch or automatic routing.

**Decision.** Keep Nemotron for isolated research if needed. On this host even the bounded alternative is slow on tool schemas. The production Qwen path is the most effective on both tested task mixes. Retain explicit verification for mathematics, multi-step instructions and generated programs.
