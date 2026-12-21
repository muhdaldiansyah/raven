# V6.0.1 investigation · tool profile changes and Kapitsa prefill

Local research on e4a6991, M2 Air 16 GB, Kapitsa 0.2.45, Qwen3.5-4B MLX 4-bit, MTP 4, 32K context, thinking off. No production change. [Per-request engine counters](events.jsonl).

## Original V6 traces

The [published CSV](../adaptive-routing-v6/scores.csv) measures time to the first observed text or tool event of the first call of each task. A tool event can arrive after much of its generation. The private V6 timing records also contain the first event of the second turn of follow (V5 872 ms, V6 3259 ms). Summing the first event delay of each inference-bearing turn across create, read, receipt and follow gives 3.214 vs 14.887 seconds. The increase accounts for 97.3% of the four-task wall time difference of 12.003 seconds. This is timing localization only. The older traces lack engine prefill counters.

## Focused experiment

One server, original V6 fixture oracles, reset between cases, same history within a case. Normal and stable both run chat1, create, read, inspect, chat2, receipt, follow. Between them a control runs chat1, inspect, read, create, follow. Stable exposes the same six registered schemas for file and command requests only. Dispatch restrictions and fixture authorization stay unchanged. This deliberately broadens model visibility for diagnosis. Never deploy this override. Chat remains tool-free. V6 already iterates schemas in registry order and uses common instructions for these three scopes.

| First tool event, ms | Normal | Stable | Normal cached tokens | Stable cached tokens |
|---|---:|---:|---:|---:|
| create | 2853 | 3143 | 0 | 0 |
| read | 2838 | 475 | 0 | 1143 |
| receipt | 2633 | 3394 | 0 | 0 |
| follow turn 1 | 2840 | 573 | 0 | 1143 |
| follow turn 2 | 3220 | 919 | 0 | 1157 |

| Four target cases, all calls | Normal | Stable |
|---|---:|---:|
| Correct | 4/4 | 4/4 |
| Calls | 10 | 10 |
| Input | 9814 | 12316 |
| Cached | 4831 | 9525 |
| Input minus cached | 4983 | 2791 |
| Generated | 233 | 233 |
| Prefill seconds | 13.968 | 8.212 |
| Decode seconds | 3.281 | 3.254 |
| Queue seconds | 0 | 0 |
| Wall seconds | 17.413 | 11.702 |

The extra input with stable schemas coincided with less uncached work. Prefill fell 5.756 seconds against a wall time saving of 5.711 seconds. The order control holds read and inspect payloads individually fixed. Read first used 0 cached tokens and 2467 ms prefill. Read after inspect used 756 and 132 ms. Inspect after read used 756 and 178 ms. Inspect first used 0 and 2525 ms. The cold cost follows order. This supports prefix reuse as a major mechanism without isolating the exact contribution to the earlier V5 comparison.

All 19 case runs passed. All 39 measured requests had zero reported queue time. The live monitor also saw one warmup request, no gaps or drops. One fixed-order experiment, no cold server replication. The seven-case blocks took 20.714 and 15.229 seconds. These are not 24-case panel times. Two consecutive system samples near second 40 accounted for 9577 swap-out pages. System swap usage decreased from 3536 to 1861 MiB overall. Pressure stayed normal and thermal nominal. No per-process swap attribution. Treat timings as exploratory.

Do not promote the six-tool profile. It slows both transitions from chat, exposes unnecessary schemas and misses the sub-second target. Next isolate cold transitions while preserving the advertised scope. Check runtime support and memory overhead before considering retained checkpoints.

## Reproduce

Use the installed V6 benchmark environment with no other server active. Run from the repository root. The last line is a local machine health series. Only case rows are in the published-format data file.

```sh
umask 077
mkdir -p runs
out=$(mktemp "$PWD/runs/prefill.XXXXXX")
HF_HUB_OFFLINE=1 "$HOME/tarsier/.venv/bin/python" -B -m benchmarks.cache_prefill_v6_0_1.probe > "$out"
```

The probe joins Kapitsa request_finished events to foreground calls in order, checking counts and prompt token totals. Each row carries first-event milliseconds per inference-bearing turn. For the target cases sum all events, including tool continuations, excluding chat1, chat2, inspect and the reverse control.
