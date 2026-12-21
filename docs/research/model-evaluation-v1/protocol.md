# Local comparison protocol

Base revision `ee2c46d00670ad83d969c619149b94379c29eeb9`, MacBook Air M2 with 16 GiB unified memory. The benchmark is independent of chat setup, selected models and the installer. The only inputs are two existing local model directories and synthetic tasks. No network inference or third-party model code is needed.

## Checkpoints and runtime

| Arm | Model | Execution |
| --- | --- | --- |
| q | Qwen3.5-4B under `models/kapitsa/models/qwen3.5-4b-4bit` | MLX greedy, no MTP, thinking disabled |
| k | Same target with existing draft head | Managed Kapitsa 0.2.45, MTP depth 4, 32,768 context, one slot, thinking disabled |
| n | Nemotron Labs Cascade 3 30B-A3B under `models/Nemotron-Cascade-3-MLX-10.5G` | Experimental MLX with file-backed expert selection. Thinking disabled for the main panel |

Qwen has 32 text layers, full attention every fourth layer, four KV heads and a configured maximum of 262,144 tokens. The target file is 3,034,301,160 bytes. The MTP file adds 241,200,816 bytes. All 249 packed projections in the target use four bits. Nemotron has 52 layers comprising 23 Mamba, 23 MoE and six attention layers. Six routed experts out of 128 and one shared expert participate per MoE layer. Its configured maximum of 1,048,576 tokens says nothing about feasible context here. The three shards total 11,469,423,000 bytes. Local configuration and packed shapes give 118 four-bit, 13 three-bit and 33 two-bit projections. Both checkpoints use affine quantization with groups of 64. All 729 Nemotron and 1,221 Qwen target tensor names matched their indexes.

## Memory limits

The initial unmodified MLX load reached critical macOS pressure (4) and was terminated before its first answer. System swap used went from approximately 1,971 MiB before testing to 5,480 MiB immediately after termination. It subsequently receded. No stock Nemotron speed or successful resident load is reported. Do not repeat that attempt as a benchmark. No application was closed to free memory and no system memory limit was raised.

The fallback uses the stock Nemotron-H architecture in mlx-lm. During loading, read-only mappings replace the 46 expert projections. Only the routed rows of the packed weights, scales and biases enter MLX for each projection. The unique row IDs are sorted and the original index order is reconstructed for `gather_qmm`. The model keeps the original gate, number of experts, precision and math. There is no on-disk conversion. An eight-case control compares sorted and unsorted selections, including repeated IDs, against the corresponding full matrix for fc1 and fc2 in layers 1 and 51. This checks representative projections and cannot establish full-model numerical equivalence. CPU selection, copies and page faults make this materially different from a resident speed benchmark.

The fallback and comparison runs sample Tetra health, process RSS and system swap counters about once a second. Stop on memory warning or worse, serious thermal state, a 384 MiB swap increase or repeated swapouts (four of five intervals with at least 4,096 pages total). Checks are cooperative at boundaries including prefill and decode. Sampling can miss fast peaks and cannot interrupt every blocking operation. MLX cache limit is 64 MiB, prefill chunk 64 tokens. The first probe uses eight generated tokens at most, then a 64-token counting test. Retrieval places a synthetic key between equal repeated spans. These probes are intentionally bounded after the initial memory incident.

## Tasks and scoring

[Fixed cases and tests](../../../benchmarks/model_evaluation_v1/tasks.py) are a development panel. Each arm uses the same user messages, case order, output ceilings, temperature zero and a fresh conversation. Each uses its own tokenizer and chat template. A single warm-up is excluded. No Raven planner, tools or verification assists the main comparison. Timings include template and request overhead. The two MLX paths use fresh caches. Kapitsa may retain internal runtime state.

- 17 short answers cover Indonesian, English, logic, arithmetic, transformations and evidence. Strip surrounding whitespace and fold case. Additional punctuation or explanations fail the exact contract.
- Four tool tasks require a single JSON object, matching tool name and arguments, checked through Raven's text parser. These proposals never execute.
- Two Python implementations and two repairs use independent assertions on normal and edge inputs. A single Markdown fence is accepted. Parse the AST, reject imports and restricted built-ins, then send the program and assertions to Tetra's single-use macOS sandbox worker. No generated code is run in the evaluator process. The tests are finite and the sandbox is a research safeguard.
- XOR allows 1,024 tokens. Require a training loop, no imports and four probabilities that classify all inputs at 0.5. Inspect candidate implementation separately for an actual trainable hidden layer and gradient updates. Output tests alone cannot prove learning.
- Nemotron thinking repeats logic3, math3, step1 and debug2 with the original budgets including reasoning. Missing closing markers fail. No reasoning trace is exported. Compare only with those same four non-thinking tasks.

A separate compatibility pass uses `run_agent_turn` for six shared prompts and two deterministic file contracts in a temporary workspace. No MLX-generated workspace call can execute. The only approved write is the fixture's exact copy. The MLX adapter feeds Raven's prepared chat messages to local generation within this experiment. Kapitsa uses the production stream. The last four probes pass real Raven schemas for read, write, edit and calculation, inspect native calls without dispatch and compare arguments. For MLX the benchmark reads one XML call through the installed Qwen-style parser shared by the two templates. This is a proposal test, not a production tool adapter. A separate metadata monitor attaches to each compatibility pass. No session recording is requested.

Correct tasks/minute equals 60 times accepted tasks divided by summed elapsed seconds, including grading on the raw panel. Failed attempts consume time. Setup, warm-up and process teardown are excluded. TTFT is the first MLX stream part or Kapitsa visible text callback. Effective prompt throughput is input tokens divided by TTFT. Decode throughput pools tokens after the first over elapsed time after TTFT for replies of at least 16 tokens. End-of-stream accounting can differ across runtimes. RSS sums the harness and managed server when present. Metal allocations, file-backed pages and RSS overlap. Never add them. Swap and thermal readings are system-wide. All measurements are single-pass observations.

## Reproduce on an already provisioned Mac

Use Python 3.12 with the optional [lab environment](../../../experiments/requirements.txt) and safetensors. The measured environment used MLX 0.33.0, mlx-lm 0.32.2, NumPy 2.5.5, transformers 5.27.1 and safetensors 0.8.0. Close inference sessions first. Do not run the arms concurrently. Verify that Raven already selects Qwen and Kapitsa. Stop on any health warning. Keep raw JSONL files private in the ignored runs directory.

```sh
cd ~/raven
set -eu
umask 077
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false PYTHONDONTWRITEBYTECODE=1
P="$HOME/tarsier/.venv/bin/python"
B=runs/model-comparison-repeat
mkdir -p runs
mkdir "$B"
M=benchmarks.model_evaluation_v1
"$P" -m "$M.probe" n > "$B/n-probe.jsonl"
for arm in n q k
do
  "$P" -m "$M.run" "$arm" > "$B/$arm.jsonl"
done
for arm in n q k
do
  "$P" -m "$M.run" "$arm" --assisted > "$B/$arm-assisted.jsonl"
done
"$P" -m "$M.probe" q > "$B/q-probe.jsonl"
"$P" -m "$M.summary" "$B" "$B"
```

Only the sanitized score table and aggregates belong in Git. System load, disk cache, date in the Raven system message, model revisions, tokenization and thermal state can affect a repeat.

### Sensitivity and audit

A supplementary check strips one enclosing JSON Markdown fence before regrading tool arguments. This was added after observing formatting errors. It never changes the primary score. Tool schema results are a separate experiment. Exact parsing, content after stripping a fence and successful proposal formation measure different requirements.

The scope is local evaluation only. The study does not assess training-set overlap, model families in general, other quantizations or the effect of a larger reasoning budget. The monitored pass includes the two identical deterministic controls for every arm. Their credit belongs to Raven. Private raw records can be inspected locally for grading disputes. Published CSV uses q, k and n as defined above. MLX memory and system swap in the JSON are MiB. Combined process RSS is a sampled peak. The Nemotron raw and thinking subsets share a process and its peak.

### Local integrity checks

Raven's pinned Kapitsa file verification succeeded. The three Nemotron shards matched the SHA-256 values in their local download metadata for revision `a57d0b7e6d70db7dbf08f3dda3830c647db4c600`, in shard order.

```text
acfbf7e10e15800df78d05632775ebb0317d05b5b41465c6ca3ed03049a701e3
35ba1aad92e9d8da07adfb2b98f6ea2ad90bf97384f496fd5806eb433f83699e
d27c2a5c7becb412838a10b68ca9e77f9225727d73ba3d5ebd41d14eb1d6df4e
```
