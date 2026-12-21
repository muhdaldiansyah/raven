# Raven Model Evaluation V1.1 · Intelligence attribution

**No general increase in task success was demonstrated.** On the same local Qwen3.5-4B and Kapitsa MTP4, the full Raven V5 foreground lost three net successes on 26 historical tasks and gained one on 14 locked transfer tasks. There is evidence of useful individual routes and a real cost to activating tools on text requests. Keep the model fixed and investigate routing before expanding inference budgets.

[Protocol and reproduction](protocol.md) · [All 14 historical failures](history.md) · [Case scores](scores.csv) · [Timing and paired statistics](metrics.json) · [Implementation](../../../benchmarks/intelligence_attribution_v1_1/)

## What changed

The primary score follows V1, including its allowance for one Python fence. Semantic scoring additionally recognizes explicit final values within prose and fenced JSON. Shape measures form alone. Strict success requires both V1 success and shape. A correctly formatted wrong answer earns shape credit only. Each column has a different interpretation.

| Panel and configuration | V1 pass | Semantic | Shape | Strict success | Zero inference successes |
| --- | ---: | ---: | ---: | ---: | ---: |
| History A · raw | 12/26 | 15 | 18 | 11 | 0 |
| B · interactive system prompt | 14/26 | 15 | 19 | 11 | 0 |
| C · agent routing and tools | 9/26 | 13 | 8 | 5 | 0 |
| D · answer verification | 9/26 | 12 | 8 | 5 | 0 |
| E · recovery and evidence | 9/26 | 12 | 8 | 5 | 0 |
| F · production foreground | 9/26 | 12 | 8 | 5 | 0 |
| Transfer A · raw | 7/14 | 7 | 14 | 7 | 0 |
| Transfer F · production foreground | 8/14 | 12 | 8 | 6 | 3 |

| F relative to A | Wins / losses / ties | Difference in percentage points | Paired bootstrap 95% interval | Exact p |
| --- | ---: | ---: | ---: | ---: |
| History V1 | 2 / 5 / 19 | −11.5 | −30.8 to +7.7 | .453 |
| History semantic | 2 / 5 / 19 | −11.5 | −30.8 to +7.7 | .453 |
| History shape | 0 / 10 / 16 | −38.5 | −57.7 to −19.2 | .002 |
| Transfer V1 | 3 / 2 / 9 | +7.1 | −21.4 to +35.7 | 1.000 |
| Transfer semantic | 6 / 1 / 7 | +35.7 | 0 to +64.3 | .125 |
| Transfer shape | 0 / 6 / 8 | −42.9 | −71.4 to −21.4 | .031 |

These small panels do not establish a population effect. Semantic and shape tests are exploratory. The transfer answers with correct content but additional prose were arith3, format1, evidence4 and step3. A strict interface would still reject them. One categorical logic answer regressed. Neither model nor production code changed.

| V1 outcome by domain | History A → F | Transfer A → F |
| --- | ---: | ---: |
| Comprehension or word instructions | 3 → 0 of 4 | 1 → 1 of 2 |
| Logic | 2 → 2 of 4 | 2 → 1 of 2 |
| Math | 0 → 1 of 4 | 1 → 3 of 4 |
| Multi-step | 0 → 0 of 2 | 0 → 0 of 2 |
| Grounding | 3 → 2 of 3 | 2 → 1 of 2 |
| JSON proposals | 1 → 0 of 4 | — |
| Python implementation | 2 → 2 of 2 | 0 → 1 of 1 |
| Python repair | 1 → 2 of 2 | 1 → 1 of 1 |
| XOR | 0 → 0 of 1 | — |

## Attribution

The system prompt gained four cases and lost two. It fixed two JSON wrappers, the liar puzzle and the shared-list bug. It regressed on the key holder and integer division. Net V1 gain was two with no net semantic gain. The move from B to C gained math1 and debug1 but lost seven, including three JSON proposals. The verifier then suppressed one semantically correct noncompliant draft following a tool failure. No V1 pass changed from C through F. No explicit recovery event fired on the live primary panels. Tool continuations still occurred. Cross-turn benefits are unidentifiable here. The [controlled probes](history.md) separately demonstrate repair and receipt retrieval.

On transfer, arith1, arith2 and evidence5 took 1.9–3.1 ms each with zero inference. Raw Qwen had already passed two. Removing only exact routing led to two passes in four calls on these three cases. The percentage calculation regressed, the expression still passed via the calculator and lookup still passed via generation. Thus three direct successes saved work and only one was uniquely rescued relative to the bypass. Relative to raw Qwen the direct win was instead the expression. The other transfer wins were calculator-backed unit pricing and model-generated Python. A retry after two failed calculations gave the right final value on the seating problem, with an unverified status and extra prose. It earned semantic credit only.

### Targeted leave-outs

The following subset is exploratory and intentionally enriched for failures. Columns give V1 passes, semantic passes and recorded operations (including denied attempts). Instructions only means a single model call with the complete agent system text and no schemas. No notes keeps the production schemas and execution loop while removing their additional system instructions.

| Matched sample | Instructions only | No notes | Full |
| --- | ---: | ---: | ---: |
| History, 13 | 8 / 9 / 0 | 2 / 4 / 10 | 2 / 5 / 7 |
| Transfer, 7 | 3 / 3 / 0 | 2 / 4 / 3 | 2 / 6 / 3 |

The native path with or without notes attempted file actions where the user asked for JSON. Removing just the instructions did not fix the problem. Without schemas, all four JSON calls had correct selection and arguments after unwrapping and three complied directly. On math1 and arith4 both schema-enabled variants passed where instructions alone failed. This interaction makes a single component ranking misleading. Routing and tool execution contributed the clearest local gains, while exposing the full tool path indiscriminately had the largest observed cost.

## End-to-end cost

All values are from this study, with grading outside turn time. Count tool **effects**, including denied requests. Decode uses longer streams only. TTFT is the first runtime event on turns requiring generation. Median latency includes zero-call turns. The extra prompt volume includes cached tokens.

| Panel, arm | Total s | Median s | TTFT ms | Decode tok/s | Prompt / generated | Calls / effects | Tokens per pass | Correct/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| History A | 29.64 | .482 | 263 | 77.49 | 1,196 / 1,694 | 26 / 0 | 241 | 24.29 |
| B | 34.52 | .378 | 267 | 54.70 | 6,838 / 1,408 | 26 / 0 | 589 | 24.33 |
| C | 41.64 | .949 | 311 | 73.37 | 48,165 / 1,878 | 29 / 7 | 5,560 | 12.97 |
| D | 38.22 | .948 | 288 | 73.85 | 48,165 / 1,878 | 29 / 7 | 5,560 | 14.13 |
| E | 37.78 | .930 | 291 | 74.57 | 48,165 / 1,878 | 29 / 7 | 5,560 | 14.29 |
| F | 37.66 | .917 | 288 | 74.91 | 48,165 / 1,878 | 29 / 7 | 5,560 | 14.34 |
| Transfer A | 5.50 | .293 | 229 | 65.79 | 548 / 109 | 14 / 0 | 94 | 76.37 |
| Transfer F | 15.70 | .560 | 287 | 69.51 | 23,373 / 432 | 14 / 3 | 2,976 | 30.57 |

Three additional historical calls followed operations. On transfer the three avoided calls were offset by three continuations. A and B were effectively tied on historical throughput. The full foreground took 27% more total time on history and 2.85 times as long on transfer. Fewer generated tokens alone do not guarantee faster completion.

Main process peak sampled combined RSS was 1,703 MiB. Pressure stayed normal, thermal state peaked at fair, swap usage fell from 1,904.56 to 1,880.56 MiB, and the swapout counter did not increase. These are shared process measurements, not per-component allocation estimates. The metadata monitors observed 215 and 39 inference calls including one warm-up each, with zero drops or gaps. The monitors' operational failure counts are unrelated to the independent task grader.

## XOR budget sensitivity

Same V1 prompt, no added algorithm hints, one generation per cell, no tool effects. The first pair is reused from history. None produced an eligible executable candidate.

| Cap | Raw tokens / seconds | Raw result | Full tokens / seconds | Full result |
| ---: | ---: | --- | ---: | --- |
| 1,024 | 1,024 / 12.61 | truncated syntax | 806 / 13.87 | valid syntax, forbidden import |
| 2,048 | 2,048 / 24.00 | truncated syntax | 806 / 17.41 | valid syntax, forbidden import |
| 4,096 | 4,096 / 53.78 | truncated syntax | 806 / 20.47 | valid syntax, forbidden import |

Raw Qwen repeated helper definitions. F delivered byte-identical code across caps, including an import of random and a call treating that module as a function. The latter is a static observation. The no-import gate stopped execution. Runtime errors and individual prediction accuracy are unmeasured, with zero successful tasks out of three on each path. No runtime or training success can be inferred from a parseable snippet.

## Implications for V6

1. Distinguish requests to describe a tool call from permission to perform an action. Test that no unwanted effect is attempted. Preserve the current authorization checks.
2. Evaluate selective tool exposure and explicit final-format checks. Preserve grounded answers and separate a failed operation from the correctness of a later independent draft.
3. Detect repeated generation, validate code constraints before accepting output, and test bounded repairs with rollback to the best verified artifact. Adding tokens alone did not solve XOR.
4. Confirm on a new locked, counterbalanced panel with actual multi-turn recovery and verified outcomes. Neither this one-turn panel nor the scripted probes can estimate autonomous debugging reliability.
