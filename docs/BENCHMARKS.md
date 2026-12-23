# Benchmarks and Qualification

Measured results, qualification status and research records. Each result keeps its own conditions; results from different hardware, runtimes or revisions are not combined.

Unless stated otherwise, live measurements come from one MacBook Air M2 with 16 GiB of memory on macOS. The alpha records below are repository-maintained. Repeats on this Mac share a host and harness. No independent reproduction or live Linux or Windows acceptance is claimed.

- [Release acceptance](#release-acceptance)
- [Alternative chat models](#alternative-chat-models)
- [Preservation comparison](#preservation-comparison)
- [Qualification status](#qualification-status)
- [Startup and response latency](#startup-and-response-latency)
- [DFlash](#dflash)
- [Kapitsa](#kapitsa)
- [Documents](#documents)
- [Peer networking](#peer-networking)
- [Web lookups](#web-lookups)
- [Regression history](#regression-history)
- [Research records](#research-records)
- [Reproducing measurements](#reproducing-measurements)

## Release acceptance

`tests/acceptance.py` drives Plain Raven in a pseudo-terminal on a real model through the eight alpha gates. It copies the working tree and clones the installed model and runtimes into a disposable folder, so it downloads nothing and leaves your own settings and memory untouched. Model wording varies, so the checks look only at what Raven reports deterministically (tool lines, file contents, exit status) and at one-word answers.

```sh
python3 -B tests/acceptance.py --record acceptance.json
python3 -B tests/acceptance.py --model OTHER.gguf   # any complete GGUF in models/
```

### Alpha candidate

**8/8 gates passed** in [the candidate transcript](../benchmarks/results/2026-12-17-alpha1-m2/acceptance.json). The 17 December run used Qwen3.5-4B Q4_K_M on the M2, macOS 27.2.1, Python 3.15.2 and `b13368` with reasoning and DFlash off. The working tree contained local changes on `e60fef2`.

| Gate | Observed result | Seconds |
| --- | --- | ---: |
| Startup | Plain prompt available | 0.21 |
| First question | READY, including model load | 22.47 |
| CSV | Two query calls, three rows, Home 3.7 and Lab 0.3, no failed operation | 8.64 |
| Declined write | Approval shown, then no file created | 11.61 + 0.01 |
| Approved edit | Reopened notes.txt matched the requested correction | 6.65 |
| Cancellation | Ctrl+C to prompt after 10.74 s to first text | 0.12 |
| Recovery | Paris | 0.36 |
| Exit | Status 0 and no remaining test server | — |

The current gates require an exact READY line and reject a CSV answer marked `Task incomplete`. A correct total can coexist with a failed extra operation. Inspect `extra_failed_operation` and the actual transcript. The session has an active workspace throughout, including the READY turn. The separate preservation comparison exercises tool-free chat.

An [additional live Qwen probe](../benchmarks/results/2026-12-17-alpha1-m2/mixed-evidence.json) asked for an optional calculator double-check on the same fixture. The checked query matched all three rows. Three attempts to reuse numbers from the file failed. Both totals remained visible with a named failure and **Task completion unverified**. A follow-up with the numbers supplied explicitly produced 4.0 through the calculator. Reusing earlier numbers without supplying them was rejected again. The last answer misdescribed the current prompt. The operation record is the evidence of execution.

### Earlier acceptance records

Run 1 on 17 December 2026: MacBook Air M2 (16 GB, macOS 27.2.1), Python 3.15.2, revision `e60fef2` plus the alpha changes, Qwen3.5-4B Q4_K_M, llama.cpp `b13368`, reasoning and DFlash off. **8 of 8 gates passed.**

| Gate | Result | Time |
| --- | --- | ---: |
| Cold start to prompt | Prompt shown; the model loads in the background | 0.20 s |
| Ordinary chat | `READY`, as asked; time includes waiting for the model to load (cold) | 20.69 s |
| Checked CSV answer | `query_csv` matched 3/3 rows; totals Home 3.7, Lab 0.3 | 7.42 s |
| Denied write | Declined at the approval prompt; no file created | 9.12 s |
| Approved edit | `read_file`, then one approved `edit_file`; file reads `The meeting starts at nine.` | 4.78 s |
| Cancellation | Ctrl+C 8.35 s into the reply; back at the prompt | 0.12 s |
| Next turn | `Paris` (warm) | 0.27 s |
| Clean exit | Exit status 0; no `llama-server` left running | |

**Historical false incompletion.** A successful CSV aggregate was followed by an invalid calculator proposal. The then-current footer marked the whole task incomplete based on the last operation. The earlier gate checked the totals alone and missed that contradiction.

Run 2, after the footer change, with the same configuration: **8 of 8 gates passed** with matching results. Cold start 0.20 s, ordinary chat including model load 17.75 s, CSV 7.37 s (same extra `calculate`, now reported as `Last operation (calculate) unsuccessful`), denied write 9.25 s, approved edit 4.82 s, cancellation 0.11 s after Ctrl+C, next turn 0.27 s, clean exit. Its full record is [`2026-12-17-acceptance-qwen3.5-4b-m2.json`](../benchmarks/results/2026-12-17-acceptance-qwen3.5-4b-m2.json).

**Negative control.** At the time, the only other installed GGUF, `d1-2B-Q8_0.gguf` (`lfm3` architecture), passed 1 of 8 gates: Raven started and loaded it on `b13041`, but llama.cpp refused chat because it is a decision model without text generation. Raven originally showed only `HTTP 501`; it now relays the runtime's reason and points to `/model`. The cancellation gate then pressed Ctrl+C at an idle prompt, which closes Raven (exit status 130), and no server was left running. This tests unsupported-model handling only. Record: [`2026-12-17-acceptance-d1-2b-m2.json`](../benchmarks/results/2026-12-17-acceptance-d1-2b-m2.json).

Two runs on one machine show the gates work on this build; they do not establish a failure rate. The release tag is applied only to a commit whose acceptance run passes, and the record is regenerated for that exact commit.

## Alternative chat models

On 17 December 2026 we loaded three single-file Q4_K_M chat GGUFs on the same M2 with llama.cpp `b13041`, Python 3.15.2, an 8,192-token context, 192 output tokens per step, reasoning and DFlash off. See [model revisions, SHA-256 values, template capabilities, timings and replies](../benchmarks/results/2026-12-17-alpha1-m2/chat-models.json).

| GGUF | Architecture | Switch to ready | Cancel to idle | Workspace |
| --- | --- | ---: | ---: | --- |
| SmolLM3 3B | smollm3 | 5.136 s | 63 ms | Unsupported |
| Granite 3.3 2B Instruct | granite | 1.677 s | 63 ms | Unsupported |
| SmolLM2 1.7B Instruct | llama | 1.256 s | 65 ms | Unsupported |

We switched in table order. Each answered Paris, recalled 4739 after another turn, streamed at least three chunks before cancellation, then recalled the value again. An oversized prompt (`9!` repeated 5,000 times) failed without changing history. Recall worked again, and reset cleared the session. Granite and SmolLM2 sometimes added a period to digits-only replies. These are smoke checks. They do not test long-history summary fidelity or establish a performance ranking.

All three templates reported a system role and `supports_tool_calls=false`. Separate lower-level requests for a read and a calculation produced raw unparseable calls or prose without execution. In the foreground, all six workspace requests now stop with guidance before generation. Each previous process exited on switch. A deliberately incomplete GGUF failed to start, the previous chat model was restored and the code was recalled. Switching to Qwen preserved recall. Switching to the d1 negative control and back to SmolLM3 left chat usable.

This table predates reading tool calls from reply text. SmolLM3 and Granite report `supports_tools=true`, so their workspace requests now run, while SmolLM2 reports `false` and stays blocked. A later probe on `b13041` and the same weights found that SmolLM3 calls `read_file`, `calculate` and `edit_file` this way. Under Raven's instructions, Granite answered without tools. No new record was published for that probe.

## Preservation comparison

### Alpha candidate

Use the [protocol and submission guide](../benchmarks/README.md) to rerun this comparison. The case file is unchanged. Schema 2 records execution outcomes, per-turn measurements and hashes, applies the same prompt reuse policy in all arms, and restricts automated approvals to fixture edits.

The Qwen3.5-4B reference run used temperature 0, seed 271828, reasoning and DFlash off and one 32,768-token slot on `b13368`. The [summary](../benchmarks/results/2026-12-17-alpha1-m2/summary.json) identifies the dirty source tree by hash. The [104 rows](../benchmarks/results/2026-12-17-alpha1-m2/results.jsonl) include all first attempts, repeat checks and the eight actions. Turn medians use 38 first-attempt conversational turns per arm. The TTFT clock stops at the first nonblank visible text.

| Arm | Cases passed | Median visible TTFT | Median turn | Median scenario | Median decode tok/s | Median final input tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A · Direct | 22/24 | 0.275 s | 0.374 s | 0.490 s | 21.27 | 31.5 |
| B · Raven Chat | 22/24 | 1.475 s | 1.526 s | 1.765 s | 21.13 | 248.5 |
| C · Workspace | 22/24 | 9.115 s | 9.229 s | 9.565 s | 21.23 | 1791.5 |

Chat matched all 24 direct pass/fail decisions. Both failed IF6 and SI4. Workspace retained 21 of the 22 direct passes (95.5%), lost SI3 by adding prose to a yes/no response and gained IF6 by spelling KUCING correctly. On SI4 it gave the correct count in a sentence, which failed the number-only rule. Four repeated cases had stable pass/fail outcomes. These checks cover a narrow set of short prompts and allow some differences in formatting.

Median turn time increased by 1.152 s in chat and 8.855 s with tools compared with the direct model. The rotation and fresh folders make prefix reuse uneven. The differences include extra prompt tokens, fitting and tool work. They do not isolate Python overhead or predict a continuous warm session.

All eight actions passed in 106.62 s of action time. We saw nine successful operations and one expected denial. Reviewing the action text against the fixtures found no false success in eight cases and no false incomplete status among seven non-denial cases. MT5 invoked the calculator successfully. No first-attempt C conversation turn had a false incomplete status (0/38). The refusal in AC8 correctly left the file unchanged. AC7 included extra prose accepted by its permissive check. The AC6 repair matched the expected source structure. No generated code was executed.

A separate [continuous session probe](../benchmarks/results/2026-12-17-alpha1-m2/session.json) used six short prompts per mode. It waited for prefix preparation between prompts and allowed only the calculator. Over five follow-ups per mode, median time to the first terminal output was 220 ms in chat and 264 ms in the same workspace. Median completion took 309 and 364 ms respectively. All twelve answers matched expectations. The probe used a 64-token ceiling and different prompts, so keep these timings separate from the comparison above.

A further live run seeded 100 synthetic turns and triggered compaction with a 4,096-token output reservation. Raven recalled KESTREL, kept the 100 originals unchanged and returned in 76.99 s. This checks a single label in a repetitive history. See [how to reproduce both probes](#reproducing-measurements).

### Earlier comparison

Does Raven keep what the model can already do? [`benchmarks/preserve.py`](../benchmarks/README.md) runs 24 conversational cases (instruction following, short knowledge and reasoning, and multi-turn memory; 12 English, 6 Indonesian, 6 Malay) through three matched conditions on one server, and 8 action cases end to end. Every check is a deterministic string or file check fixed before the run. The method and its limits are in [`benchmarks/README.md`](../benchmarks/README.md); every answer is in [`results.jsonl`](../benchmarks/results/2026-12-17-qwen3.5-4b-m2/results.jsonl).

Run on 17 December 2026: MacBook Air M2 (16 GB, macOS 27.2.1), Qwen3.5-4B Q4_K_M, llama.cpp `b13368`, temperature 0, fixed seed, reasoning and DFlash off.

| Arm | Passed (of 24) | English (12) | Indonesian (6) | Malay (6) |
| --- | ---: | ---: | ---: | ---: |
| **A** Model directly, no Raven text | 22 | 11 | 5 | 6 |
| **B** Raven chat | 22 | 11 | 5 | 6 |
| **C** Raven with workspace tools | 22 | 10 | 6 | 6 |

| Comparison | Retained | Lost | Gained | Both failed | Preservation | Net change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A → B | 22 | 0 | 0 | 2 | 100% | 0 |
| A → C | 21 | 1 (SI3) | 1 (IF6) | 1 (SI4) | 95.5% | 0 |

- **Raven chat preserved every case** and gave the same pass or fail as the bare model on all 24. Both failed the same two: IF6 (`KATUK` for "kucing" in capitals) and SI4 (counted 4 words in a 5-word quoted note).
- **With tools, one loss and one gain.** SI3 asked "Is 17 a prime number? Answer yes or no." C answered `Yes, 17 is a prime number.`: correct, but it broke the requested format. C passed IF6 (`KUCING`). On SI4, C gave the right count (5) in a full sentence, so it failed the format check where A and B gave the wrong number.
- **Unexpected tool calls in C: 3 of 24 cases.** In three multi-turn cases the model called `calculate` for arithmetic on numbers from an earlier message. One call succeeded. Two were rejected because the calculator accepts only numbers from the current message, and the final answers (17 and 2) were right. The archived conversation rows omit execution footers, so the historical false-incompletion rate cannot be recovered from these rows.
- **Sentinel repeats** (IF1, SI2, MT2, MT5, three runs each) were stable in all three arms.
- **Actions: 8 of 8 passed** in C: calculation (1234 × 5678), a CSV aggregate, two reads, an approved edit, repairing a failing function, an Indonesian request not to open a file (it was not opened), and a delete declined at the prompt (the file remained). No reply claimed a change that the files did not show. The two edits were verified by reopening the files, but Raven's project checks stayed partly inconclusive: static analysis reported `NOT_RUN` because the optional Pyflakes was not installed, and the edit to a text file also had no syntax check.

Times are not comparable across arms here. Arm A disables prompt reuse, and arm C starts each case in a new empty folder, so its tool instructions are prefilled cold every time (median 7.6 s against 0.4 s for A and B). In a real session the workspace stays fixed and follow-up turns reuse the cache.

**What this does and does not show.** One run per case on one machine and one model, with checks written by the maintainer: a regression signal for this build, not a measure of general quality. The uncertainty of one- or two-case differences is unknown. No blinded human review was done, and the action cases were not compared against the bare model with a generic tool harness.

## Qualification status

The earlier Core V1 evaluation covered the terminal, local inference, memory, tools and bounded scheduling, with live tests on an Apple M2 MacBook Air (16 GiB, macOS 27.2.1) running llama.cpp b13171 and Qwen3.5-4B-Q4_K_M at 32,768 context tokens with reasoning and DFlash off.

| Platform | Runtime archive | Live evidence |
| --- | --- | --- |
| macOS arm64 | `bin-macos-arm64.tar.gz` with Metal | Apple M2 with 16 GB RAM, including the Default and earlier Qwen4 Ora (`qwen4exp`) runtime measurements |
| macOS x86_64 | `bin-macos-x64.tar.gz` | Offline and mocked checks only |
| Linux x86_64 and arm64 | `bin-ubuntu-x64.tar.gz` and `bin-ubuntu-arm64.tar.gz` | Offline and mocked checks only |
| Windows x86_64 and arm64 | `bin-win-cpu-x64.zip` and `bin-win-cpu-arm64.zip` | Offline and mocked checks only |

Live qualification remains limited to the recorded hardware and models. Windows descendant-process cleanup and Ctrl+C responsiveness, and Linux shared-library startup, have mocked coverage. Context V2's reduced-scope release records M2 checks for capacity, compaction, recovery, and cancellation.

## Startup and response latency

Measured on one MacBook Air M2 with 16 GiB, macOS 27.2.1, Python 3.15.2, and the same verified Qwen3.5-4B Q4_K_M weights and b13171 runtime in both revisions. Plain runs used a 32,768-token context, reasoning off, unchanged sampling, and the standard interactive `hello` prompt with networking offline. A PTY measured launch to the input prompt and input submission to visible output. Runtime timings measured prefill and decode separately. Before refers to the revision of 16 December 2026 that retired distributed computing.

| Metric | Before | After |
| --- | ---: | ---: |
| Startup to interactive interface | 0.19–0.24 s | 0.20–0.22 s |
| Model preparation through ready runtime, including local asset checks | 2.20–2.23 s on repeat launches, 7.59 s on the first run | 2.25–2.43 s |
| Actual TTFT, immediate input | 8.23 s on repeat, 13.60 s on the first run | 8.42 s |
| Actual TTFT, input after idle or preparation | 8.20 s after a 9 s idle | 0.19 s after preparation |
| Follow-up TTFT | 0.29 s | 0.27 s |
| First response total, immediate / after idle or preparation | 8.62 s on repeat, 13.97 s on first run / 8.59 s | 8.81 s / 0.56 s |
| Follow-up response total | 0.67 s | 0.64 s |
| Decode throughput | 23.3–24.1 tok/s | 23.9–24.1 tok/s |
| Idle process RSS before loading | 42.8 MiB | 42.8 MiB |
| Idle process RSS with model loaded | 4.30 GiB after the follow-up | 4.24 GiB after preparation, 4.29 GiB after the follow-up |

The prepared run spent 5.97 s on background prefill. The first request reused 1,448 cached tokens and processed 13 prompt tokens, compared with 1,461 processed on demand. The immediate-input repeat remained about as fast from launch through first visible text. Preparation moves the model load and most first-prompt computation into typing or idle time, and holds the model and runtime memory earlier. `--messaging-only` avoids that idle allocation. The RSS figures cover Raven and its server processes. Total system and Metal memory pressure remain unmeasured. Launch timings varied even on this host. Windows and Linux live startup timings remain unmeasured.

**Runtime note.** These measurements used `b13171`. The current optimized runtime for the Default on Apple Silicon is `b13368`; a smoke check on the M2 found byte-identical replies and unchanged decode speed versus `b13171`, but the table above has not been repeated on `b13368`.

### Startup verification and cancellation on 19 December 2026

One M2 comparison used the working tree at `6666359` with Auto Coding enabled, before and after the verification and cancellation changes. Each launch used a fresh Python process, Qwen3.5-4B, DFlash, reasoning off, no tools and a 64-token limit. Timings start at background launch. The first prompt asked Raven to remember LIME and reply only OK. All first replies were OK.

| Launch | Model ready, before → after | First visible text, before → after |
| --- | ---: | ---: |
| llama.cpp b13368, immediate input | 7.77 → 7.64 s | 9.05 → 8.92 s |
| Kapitsa 0.2.45 after llama.cpp, waiting for prefill | 9.41 → 9.22 s | 11.22 → 11.04 s |
| Kapitsa repeat launch, waiting for prefill | 4.00 → 3.74 s | 5.83 → 5.58 s |

The OS file cache was uncontrolled. Kapitsa took 1.36–6.70 s from spawn to ready. A separate warm-file check with an empty process digest cache verified the same 14 MLX files in 2.25 s serially and 1.45 s with target and draft reads overlapping. Both finish before spawn. Cancelling 50 ms into verification took 2.25 s to join the startup worker before and 3 ms after. The revised launch never spawned a server in that check.

In a separate Kapitsa chat, cancellation 35 ms after sending a long prompt released the foreground turn in 161 → 11 ms. The immediately submitted recall request returned `4739` with 236 of 265 tokens cached in both runs. Cancellation through first recall text took 3.18 → 3.19 s. The server can finish a prefill chunk after disconnect. Smaller chunks improved that wait but slowed an uninterrupted 1,638-token prefill from 3.09 s to 3.96 s at 1,024 and 5.45 s at 512. Raven keeps the default. These single observations do not establish a consistent end-to-end speedup.

## DFlash

The tested M2 ran some code and JSON faster with DFlash and some prose and Indonesian/Malay slower. Under `b13368`, DFlash output equivalence beyond a smoke check is not qualified; see the known limitation in [Architecture](ARCHITECTURE.md#inference-runtime). These observations come from an earlier private study (InferLab EXP-002) whose raw records are not public; treat them as background until a public rerun exists. DFlash stays off by default.

## Kapitsa

### Coding runtime comparison

On 19 December 2026, one Apple M2 ran three independent Raven Plain turns per runtime at `6666359`, llama.cpp first. Both used Qwen3.5-4B, reasoning off, 32,768 context tokens, temperature 0, seed 271828 and a 320-token output limit. Each turn started with empty history and a warmed system prompt, without tools. Times cover submission through the complete streamed reply. The Python checks were by inspection and the parsed JSON was compared with the expected array.

| Task | Kapitsa 0.2.45 DFlash tree (MLX 4-bit) | llama.cpp b13368 DFlash (GGUF Q4_K_M) |
| --- | ---: | ---: |
| Merge unsorted closed intervals without merging adjacent integers | 3.425 s, pass | 2.337 s, merged adjacent integers |
| Binary search for the first occurrence, or −1 | 1.160 s, pass | 1.860 s, pass |
| JSON totals and distinct IDs by region | 1.009 s, wrong count | 1.529 s, wrong count |

Both reported three distinct IDs for the west region instead of two. Kapitsa wrote more comments in the interval answer (279 output tokens versus 117). Its total foreground time was 5.594 s versus 5.726 s, with a longer separate startup (9.84 s versus 7.85 s). Auto prefers Kapitsa for Coding based on the extra correct answer and lower latency on the two matching replies. Different quantizations and one run per task limit the comparison. It cannot establish general accuracy, reliability or a consistent speedup.

### Workspace context on 19 December 2026

One paired M2 run compared `5d5db47` with the [prefix changes](ARCHITECTURE.md#inference-runtime) using Qwen3.5-4B, Kapitsa 0.2.45, MTP depth 4, 32,768 tokens, reasoning off, temperature 0 and seed 271828. All eight replies matched. The table shows three recall turns after preparation. [Synthetic histories, other turns and background costs](../benchmarks/results/2026-12-19-context-kapitsa-m2.json) include the slower cases.

| Recall after | Uncached prompt tokens | First text, ms | Through commit, ms |
| --- | ---: | ---: | ---: |
| Ninth exchange | 1,599 → 25 | 3,648 → 212 | 3,712 → 285 |
| Query over 512 characters | 655 → 49 | 2,321 → 378 | 2,379 → 447 |
| Prior result label in a seeded 40-exchange session | 2,455 → 55 | 6,639 → 400 | 6,788 → 477 |

In the result-label case the first clean checkpoint took 6.72 s in the background. Across all three requests in that session, including three added one-token warmups, uncached tokens fell from 7,362 to 5,083 and elapsed time from 20.87 to 15.07 s. Short sessions may pay the preparation cost without benefiting. These measurements do not establish faster prefill per token.

For 100 repetitive exchanges, planning alone used 13 → 11 tokenizer requests. The summarizer input fell from 2,073 to 1,636 tokens for the same 71 exchanges. A separate live `tests/measure_turns.py --pressure` run recalled KESTREL and preserved all 100 originals in 37.39 s.

### Follow-up during checkpoint preparation

On `21eb6ed`, waiting for the first clean checkpoint in the same 40-exchange case took 6.63 s. In a [matched interruption run](../benchmarks/results/2026-12-19-preparation-kapitsa-m2.json), the second question arrived 650 ms into preparation. The baseline client disconnected, but Kapitsa finished a 2,048-token chunk and discarded it. The follow-up and the next warmup each reread the history. With [prefix matching](ARCHITECTURE.md#inference-runtime), the first checkpoint finished once and served both requests.

| Three turns, one M2 run per version | `21eb6ed` | Reuse matching work |
| --- | ---: | ---: |
| Background requests after commits | 3 (1 cancelled) | 3 |
| Foreground / background tokens processed | 5,019 / 4,545 | 2,579 / 2,504 |
| First text on turns 2 and 3 | 10.84 s / 385 ms | 6.20 s / 383 ms |
| Total time through commits, including foreground waits | 18.80 s | 13.43 s |
| Elapsed through final preparation, excluding input pauses | 25.67 s | 13.86 s |

All three replies matched. Elapsed time counts overlapping work once and includes the unused final warmup (205 → 206 ms). A session ending after the first turn can still pay for the whole first checkpoint. Timings varied even before the interruption. A preliminary run with the same processed token counts took 15.01 s. These runs do not establish average latency, memory or energy savings.

### Workspace tool calls on 19 December 2026

One five-task Plain session on `cda2b41` and one with the tool changes used the same disposable workspace path, fixtures and one-second input pauses. Both ran Qwen3.5-4B MLX 4-bit on the M2 with Kapitsa 0.2.45, MTP depth 4, reasoning off, temperature 0 and seed 271828. [Prompts, proposals, results and source hashes](../benchmarks/results/2026-12-19-tools-kapitsa-m2.json) include the unsuccessful cases. Times cover submission through the next prompt, including processing after approval and excluding typing pauses. Counts cover foreground generations only.

| Task | Seconds before → after | Generations | Failed calls |
| --- | ---: | ---: | ---: |
| Grouped CSV totals | 4.14 → 2.75 | 4 → 3 | 1 → 0 |
| Declined creation | 1.27 → 1.00 | 1 → 1 | 0 → 0 |
| Approved edit | 2.78 → 2.84 | 3 → 3 | 0 → 0 |
| Group, combine and multiply | 13.14 → 11.11 | 7 → 5 | 4 → 2 |
| Explicit sum | 7.93 → 8.07 | 2 → 2 | 0 → 0 |
| **Total** | **29.26 → 25.77** | **17 → 14** | **5 → 2** |

Both reached four expected outcomes, with seven successful calls and one expected denial each. The denied file stayed absent and the reopened edit matched. Neither reproduced the earlier path errors. Exact duplicate calls fell from one to zero. The grouped totals were correct in both runs. Only the first run followed them with a failed single-operand calculation, leaving completion unverified.

The multi-step task stayed unverified. The revised run obtained both group totals, then copied values instead of using their IDs. Neither run completed the multiplication. These development cases establish neither a general speedup nor a higher first-call success rate.

#### Follow-up on the grouped calculation

We isolated the fourth prompt above in fresh disposable Plain sessions on the same machine and runtime. Each used the same workspace path, `examples/sales.csv`, the READY warmup, `/reset` and one-second input pauses. Times run from prompt submission to the next prompt. The counts exclude preparation and warmup.

| Version | Correct group IDs used | Failed calls | Exact duplicates | Foreground generations | Seconds | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `305007d` | 0/2 | 2 | 0 | 5 | 11.56 | Unverified |
| Grouped calculation with IDs in cells | 2/2 | 0 | 0 | 4 | 5.07 | 0.29, verified operands and arithmetic |

Both runs requested raw rows and then grouped totals. The raw Home row and the Home total both equaled 3.7. An intermediate build that added parentheses and suggested the ID expression while leaving values in the cells still produced two rejected calls. With the IDs in the cells, Qwen proposed `(E4 + E5) * 0.0725`. Raven recorded the sum `4.0` and product `0.29000`. This was one matched task, with no repeat of the other four prompts.

### Decode and follow-ups on 19 December 2026

On an 8-core GPU M2 with 16 GiB, Kapitsa 0.2.45 used the same Qwen3.5-4B MLX 4-bit target, precise profile, one 32,768-token slot, reasoning off, temperature 0 and seed 271828. Only the drafter changed. Each column is the mean of two runs in MTP, DFlash, DFlash, MTP order. Each run started a new server, warmed Raven's chat system prompt and streamed 224 tokens per case. [Prompts, timings, hashes and verification cycles](../benchmarks/results/2026-12-19-kapitsa-m2.json).

| Decode, tok/s | MTP depth 4 | DFlash tree | Change |
| --- | ---: | ---: | ---: |
| Python LRU cache | 60.7 | 81.6 | +34% |
| Python date ranges | 63.8 | 78.7 | +23% |
| JSON records | 72.1 | 105.5 | +46% |
| English essay | 41.8 | 45.7 | +9% |
| Indonesian article | 28.5 | 23.9 | −16% |

The LRU reply needed 71 target verification cycles with MTP and 46 with DFlash. Indonesian went from 144 to 154. DFlash takes longer per cycle, so it pays only when the model accepts enough tokens together. In a separate 160-token LRU test without the system prompt, increasing MTP depth from four to seven saved just one cycle (54 to 53) and slowed decoding from 59.4 to 52.9 tok/s. MTP stays the default.

With 1,766 workspace tokens cached and tools in the prompt, a single additional pair of runs took 72 versus 49 cycles for the LRU reply and 55 versus 38 for JSON (MTP versus DFlash). Outputs matched within each pair. No tools ran.

**Quality and scope.** Each case's output hash prefix matched across all four runs. In a separate chat check with Raven's system prompt and no tools, the decoders returned identical text on all 38 turns of the [24 conversation cases](../benchmarks/cases.json). Both passed 21/24 and missed IF6, IF8 and SI4. These short samples do not establish general equivalence or sustained throughput. An earlier probe without the system prompt produced different Indonesian text.

**Workspace follow-ups.** In the six-turn workspace conversation from `tests/measure_turns.py`, waiting for each warmup, the median of five follow-ups dropped from 739 to 206 ms to first text and from 1,592 to 506 ms through the next warmup. One MTP run each, identical foreground request hashes and replies. The change puts the [checkpoint](ARCHITECTURE.md#inference-runtime) after the attributed query. In a separate 2,142-token request, cached tokens rose from 1,766 to 2,109.

**Terminal checks.** In disposable workspaces without pauses, MTP and DFlash each passed 7/8. The approval check denied the absolute path to the intended notes file because it requires the literal relative path. Repeating at one fixed workspace path with a one-second pause before each request, the original revision and both revised modes passed 8/8, including cancellation and cleanup. The same checks ran with DFlash enabled in the disposable configuration. All three still made extra unsuccessful CSV operations. The runs varied in tool latency and do not establish faster tool use with DFlash.

### Earlier measurements

Kapitsa 0.2.45 runs the Default on Apple Silicon ([Architecture](ARCHITECTURE.md#inference-runtime)). Both runs below used the M2, macOS 27.2.1, Python 3.15.2, revision `100e56a`, reasoning off and a 32,768-token context: [Kapitsa with MTP drafting](../benchmarks/results/2026-12-18-acceptance-qwen3.5-4b-kapitsa-m2.json) and [llama.cpp `b13368`](../benchmarks/results/2026-12-18-acceptance-qwen3.5-4b-llama-m2.json), the latter with the Kapitsa model moved aside (its only local change is the untracked Kapitsa record). One run each.

| Gate | Kapitsa | llama.cpp |
| --- | ---: | ---: |
| Startup | 0.21 s | 0.23 s |
| First question, including model load | 10.87 s | 20.90 s |
| CSV | 6.42 s | 8.41 s |
| Declined write | 1.40 s | 10.50 s |
| Approved edit | 4.48 s | 5.37 s |
| First text before the cancel | 1.85 s | 9.34 s |
| Recovery after the cancel | 2.10 s | 0.54 s |
| Gates passed | 8/8 | 8/8 |

**Open: tool-use detours.** Both runtimes reached the correct results. In Kapitsa's CSV and edit turns the model first guessed `demo/…` paths and misused `calculate`, with four and two failed operations ending in *Task completion unverified*; llama.cpp's same turns had none. A second Kapitsa run on the same code repeated them exactly, and an earlier one had a single failed `calculate`. The chat templates are byte-identical, so the difference comes from the weights (MLX 4-bit, affine with group size 64, against GGUF Q4_K_M) and decoding numerics. Two turns cannot rank the two quantizations; a larger tool-use comparison is still to be run.

**Recovery after a cancel** took 2.10 s against 0.54 s. Kapitsa finished the cancelled request about 0.1 s after disconnect. The next prompt reused only the 1,771-token system and tools prefix of 2,085 tokens, with 1.41 s spent on prefill. These runs predate the checkpoint change above.

**MTP statistics.** Kapitsa 0.2.45 reports per request the prefill time and the number of MTP verify cycles, plus decode time and tokens per second through its authenticated engine events. Tokens per cycle, (completion − 1) / cycles, follow from these; they are a lower bound on drafting gain, not an acceptance rate. Drafted, accepted and rejected tokens are not exposed and are not estimated.

**Startup verification.** With a warm page cache on the M2, SHA-256 of Kapitsa's MLX files took 1.89–1.93 s, and of the GGUF 1.74–1.83 s (three runs each). Existence and size checks took under 1 ms, and Kapitsa took about 2.65 s from spawn to ready. Raven used to hash both files before a Kapitsa start. It now hashes the GGUF only when llama.cpp loads it, which saves an estimated 1.8 s per Kapitsa start without skipping the check on any loaded file.

An earlier runtime evaluation on 18 December 2026 compared the two on the same M2, one run per case, starting each case on a cool chip:

| Measure | llama.cpp Q4_K_M | Kapitsa MTP |
| --- | ---: | ---: |
| Decode, Indonesian / prose / code (tok/s) | 24.6 / 24.3 / 24.5 | 31.9 / 42.3 / 65.8 |
| Decode after about 3 minutes of sustained load (tok/s) | 13–16 | about 20 Indonesian, 30 prose, 41–48 code |
| Prefill of an 8K-token prompt | 26.1 s | 13.2–14.3 s |
| Raven's quality cases (`benchmarks/cases.json`) | 22/24 (17 December record) | 22/24, tools 20/20 |
| GPU allocation | 4.1 GB | 3.6 GB |

The earlier DFlash run used chain verification and decoded Indonesian at 23.4 tok/s. It did not measure medians, other Macs or Kapitsa without drafting under load. The evaluation's raw records are kept outside this repository and are not published.

### Sustained load and terminal CPU time

In the 18 December M2 evaluation, each server received the same four independent prompts in rotation (English prose, Python, Indonesian prose and travel advice). The table compares requests 1–4 with 13–16, the last complete rotation in each run. Each reply hit 512 tokens. Text matched across repetitions within each runtime. No history, tools or Raven UI were involved. Decode throughput excludes the first token of each reply and uses the combined decode time.

| Direct server, early → late | Decode (tok/s) | Median first text (ms) | Four requests (s) |
| --- | ---: | ---: | ---: |
| Kapitsa 0.2.45 MTP depth 4 | 46.0 → 28.7 | 288 → 436 | 45.59 → 73.08 |
| llama.cpp b13368 conventional | 24.7 → 16.0 | 321 → 528 | 84.19 → 129.89 |

Kapitsa used 894 verification cycles in each rotation. Both runs recorded 99% median device GPU utilization, normal memory pressure and a shift from nominal to fair macOS thermal state. Sampled die temperatures peaked at 83 °C and 88 °C respectively before the slowest requests. This is consistent with thermal limiting. Clocks, bandwidth and power were unmeasured.

On 19 December, the full terminal at `a0575b0` ran the [five 224-token cases](../benchmarks/results/2026-12-19-kapitsa-m2.json) once on battery with Kapitsa MTP, an 80×24 dummy display and performance recording disabled. All five output hash prefixes matched. Kapitsa reported 23.85 s of prefill and decode across 23.93 s of foreground time. Raven used 3.26 CPU seconds during those turns.

The terminal now shows first text and completed blocks immediately and refreshes partial text on the existing 100 ms activity tick. A separate replay used the first four sustained Kapitsa replies above, evenly spacing 1,914 chunks using the recorded counts and timings. Each reply ran once per version with alternating order, Python 3.15.2 and the same dummy display. Rendered frames fell from 1,467 to 485 and process CPU time from 7.08 to 3.27 s. Both took about 45.65 s and produced identical scrollback. This isolates terminal work. The replay ran no inference and measured neither energy nor temperature.

## Documents

Document checks on a 16 GB Apple M2 used the Default model with reasoning and DFlash off. Each format had a short conversation to create, read, edit and delete a temporary file. Initial proposals confused slide boundaries and added page labels to PDF text. Both cases passed after adjustments and retesting. Review proposed content before approving, especially for exact wording and page or slide breaks. These examples cover simple documents on macOS.

## Peer networking

### Seamless Connectivity V1

Measured on 16 December 2026 on one MacBook Air M2 (16 GiB, macOS 27.2.1, Python 3.15.2) over both loopback (`127.0.0.1`) and local LAN interface (`en0`, `0.0.0.0` binding), with zero new external dependencies (`iroh==1.2.0` unchanged). Full regression suite: **660 passed, 0 failed, 0 skipped** (including `tests/test_seamless_connectivity.py`, `tests/test_peers.py`, and two-process PTY live-model smoke verification via `tests/p2p_terminal.py --live-model`).

| Metric | Baseline (before Seamless V1) | Seamless V1 |
| --- | --- | --- |
| Discovery latency (10 trials, LAN `0.0.0.0` / loopback) | Manual out-of-band ticket | 10.4 ms median (13.9 ms max) / 9.1 ms median (12.3 ms max) |
| Manual ticket exchanges / IP config in normal workflow | 1 ticket / optional IP | 0 / 0 |
| First-time SAS handshake + first message (excl. user think time) | Manual `/invite` + `/add` + `/friends` approve | 13.2 ms median (LAN) / 12.3 ms median (loopback) |
| Reconnection after restart + new port + stale DB hint | Failed (required re-invitation) | 1.38 s median (LAN) / 1.37 s median (loopback), 0 re-pairing |
| Discovery UDP traffic (2 online peers on LAN) | 0 B/s | 221.6 B/s TX (~277 B signed packet every 4 s) |
| Idle process RSS / CPU (offline vs online with discovery) | 42.8 MiB / 52.8 MiB (Iroh) | 43.1 MiB, 0.0% CPU / 52.3 MiB, 0.0% CPU |
| Offline startup to interactive prompt | 200–240 ms | 239.3 ms median (203.9–299.1 ms) |
| Mandatory cloud services / extra inference calls | 0 / 0 | 0 / 0 |

**Cross-platform qualification status:** Physical MacBook Air M2 to Windows PC LAN qualification has **not been performed** in this environment (single macOS host only). Windows `ProactorEventLoop` compatibility (`create_datagram_endpoint`, `SO_REUSEADDR`, guarded `SO_REUSEPORT`, chunked Ctrl+C polling) was designed and reviewed, but physical cross-OS LAN firewall, multicast/broadcast, and Wi-Fi/Ethernet transition tests remain open until a Windows machine is tested on the same LAN.

### Cross-Network Connectivity V1

**PARTIAL_PASS.** Single-host qualification on a MacBook Air M2 passed with independent Raven processes and identities in internet mode. Results: pairing by invitation with a dead LAN hint; the handshake through the n0 relay, then a verified direct path; messaging; authorized remote AI; restart and crash recovery; refusal of strangers; and `/offline`. Physical qualification between a Mac and a Windows PC on separate internet networks has not been run. An idle Raven in internet mode measured about 12 MB/hour of Iroh network probes.

### Retired distributed inference

Loopback and Iroh RPC inference measured slower than local Apple Silicon inference. See [Networking](NETWORKING.md#retired-distributed-computing).

## Web lookups

This summary comes from a private study whose raw records are not public. On 15 December 2026 the M2 replay found the right information in 17 of 21 answerable questions. Only 12 also passed a separate check of the linked page content. Direct release records agreed with a second publisher view in eight checks. This small study does not establish general web reliability. Use the release forms for current versions.

## Regression history

Regression counts are tied to the revision that produced them and are not a statement about the current tree.

| Revision | Result |
| --- | --- |
| 15 December 2026 | 516 regression tests passed on Python 3.12.16 and 3.15.2 with Pyflakes 3.4.0. A separate live terminal check with the installed Default covered ordinary chat, denied and approved reads, a follow-up about the approved result, and server cleanup after normal exit. |
| Seamless Connectivity V1 | 660 passed, 0 failed, 0 skipped, including the two-process PTY live-model smoke check. |
| 14 December 2026, shared foreground benchmark | 489-test qualification on the same Python versions (see [Research records](#research-records)). |

The alpha working tree ran 721 tests on each of Python 3.12.16 and 3.15.2 on the M2 with optional packages. Each passed 720 and skipped one Windows-only check. A fresh Python 3.12 environment without optional packages passed 677 and skipped 44. No live model is required for these suites.

The [CI workflow](../.github/workflows/regression.yml) specifies the full Ubuntu suite with optional packages, standard-library-only Ubuntu and macOS runs, and portable Windows checks on Python 3.12 and 3.15. Check actual job results on the candidate commit. CI skips live inference and physical terminal acceptance.

## Research records

- [Understanding vs execution](research/understanding-vs-execution-v1/README.md) covers the 18 stages of the reasoning study, including the unrun Stage 14 protocol.
- [Qwen4 Ora on M2](research/qwen4-ora-m2-v1/README.md) records the memory and throughput experiments in Indonesian. See the [user guide](USAGE.md#qwen4-ora-on-m2) for the optional 20/20 runtime profile.

- [V6.0.1 cache reuse, deterministic operations and model-mediated controls](research/cache-prefill-v6-0-1/README.md)

- [Adaptive routing V6.0, matched local evaluation](research/adaptive-routing-v6/README.md)

[Intelligence Attribution V1.1](research/intelligence-attribution-v1-1/README.md) separates Qwen, interactive prompting, tool routing and verification on paired historical and fresh tasks.

[Model Evaluation V1](research/model-evaluation-v1/README.md) compares Qwen3.5-4B on MLX and Kapitsa with a file-backed Nemotron Cascade 3 experiment on the same M2.

Earlier research was recorded in a private repository and is not publicly available. Its findings are background for hypotheses, not evidence for this revision:

- A unified-conversation study compared dialogue quality, failures and approval costs. In one fresh comparison the candidate completed 10 of 12 turns against 8 of 12 for the earlier workspace, taking 62.01 s against 49.26 s including preparation and before human approval time; another comparison tied at 12 of 18. The study itself concluded that these small exercises did not establish a general improvement. Neither measured the current revision.
- An interactive-turns case study (14 December 2026) recorded the previous shared foreground benchmark and its 489-test qualification.

New studies should be published with this repository under `benchmarks/`, including their losses; see [Preservation comparison](#preservation-comparison).

## Reproducing measurements

- **Interactive turns.** Run `python3 -B tests/measure_turns.py --allow-calculator` from the Raven folder with Default selected and reasoning and DFlash off. It measures six chat turns and six workspace turns. Only the built-in calculator can run during this probe. The final long-history measurement uses the server tokenizer and skips generation. Without the flag, any tool proposal fails the probe. Use `--pressure` separately to check live compaction, recall and preservation of the original exchanges.
- **LAN peers.** `python3 tests/p2p_terminal.py` runs two independent Raven processes over loopback in PTYs through discovery, SAS pairing, messaging, AI consent, restart with a port change, and `/offline`. Add `--live-model` for one live Human-to-Raven exchange with the local model.
- **Internet peers.** `python3 tests/p2p_internet.py` provides the `local`, `measure`, `stranger`, `idle`, `record` and `tui` procedures used for Cross-Network V1; its docstring describes each.
