# Benchmarks and Qualification

Measured results, qualification status and research records. Each result keeps its own conditions; results from different hardware, runtimes or revisions are not combined.

Unless stated otherwise, live measurements come from one MacBook Air M2 with 16 GiB of memory on macOS. Other platforms have offline and mocked coverage only.

- [Qualification status](#qualification-status)
- [Startup and response latency](#startup-and-response-latency)
- [DFlash](#dflash)
- [Documents](#documents)
- [Peer networking](#peer-networking)
- [Web lookups](#web-lookups)
- [Regression history](#regression-history)
- [Research records](#research-records)
- [Reproducing measurements](#reproducing-measurements)

## Qualification status

Raven Core V1 is ready for supervised local use. Full Core V1 qualification remains open. The Core evaluation covered the terminal, local inference, memory, tools and bounded scheduling, with live tests on an Apple M2 MacBook Air (16 GiB, macOS 27.2.1) running llama.cpp b13171 and Qwen3.5-4B-Q4_K_M at 32,768 context tokens with reasoning and DFlash off.

| Platform | Runtime archive | Live evidence |
| --- | --- | --- |
| macOS arm64 | `bin-macos-arm64.tar.gz` with Metal | Apple M2 with 16 GB RAM, including the Default and earlier Advanced runtime measurements |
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

## DFlash

The tested M2 ran some code and JSON faster with DFlash and some prose and Indonesian/Malay slower. Under `b13368`, DFlash output equivalence beyond a smoke check is not qualified; see the known limitation in [Architecture](ARCHITECTURE.md#inference-runtime). The original qualification is recorded in InferLab EXP-002 ([commit `b51748f`](https://github.com/muhdaldiansyah/inferlab/tree/b51748f/experiments/EXP-002)).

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

The [web study in AI Engineering](https://github.com/muhdaldiansyah/ai-engineering/blob/fec99fafb7abe7d95a048f406a113a7b53580878/experiments/raven-web/README.md) includes the measurements, source checks and reproduction steps. On 15 December 2026 the M2 replay found the right information in 17 of 21 answerable questions. Only 12 also passed a separate check of the linked page content. Direct release records agreed with a second publisher view in eight checks. This small study does not establish general web reliability. Use the release forms for current versions.

## Regression history

Regression counts are tied to the revision that produced them and are not a statement about the current tree.

| Revision | Result |
| --- | --- |
| 15 December 2026 | 516 regression tests passed on Python 3.12.16 and 3.15.2 with Pyflakes 3.4.0. A separate live terminal check with the installed Default covered ordinary chat, denied and approved reads, a follow-up about the approved result, and server cleanup after normal exit. |
| Seamless Connectivity V1 | 660 passed, 0 failed, 0 skipped, including the two-process PTY live-model smoke check. |
| 14 December 2026, shared foreground benchmark | 489-test qualification on the same Python versions (see [Research records](#research-records)). |

Continuous integration runs the full suite on Ubuntu with Python 3.12 for every pull request and push to `main`.

## Research records

The local AI Engineering branch `study/unified-conversation` contains the research records.

- `experiments/raven-unified/README.md` documents dialogue quality, failures, and approval costs. The study results are pinned at AI Engineering commit `9ecf1f71b640bc9cf0ce5261735a70d013750ad8`.
- `case-studies/raven-interactive-turns-2026-12-14.md` preserves the previous shared foreground benchmark, reproduction steps, and its 489-test qualification on the same Python versions.

## Reproducing measurements

- **Interactive turns.** Run `python3 -B tests/measure_turns.py --allow-calculator` from the Raven folder with Default selected and reasoning and DFlash off. It measures six chat turns and six workspace turns. Only the built-in calculator can run during this probe. The final long-history measurement uses the server tokenizer and skips generation. Without the flag, any tool proposal fails the probe. Use `--pressure` separately to check live compaction, recall and preservation of the original exchanges.
- **LAN peers.** `python3 tests/p2p_terminal.py` runs two independent Raven processes over loopback in PTYs through discovery, SAS pairing, messaging, AI consent, restart with a port change, and `/offline`. Add `--live-model` for one live Human-to-Raven exchange with the local model.
- **Internet peers.** `python3 tests/p2p_internet.py` provides the `local`, `measure`, `stranger`, `idle`, `record` and `tui` procedures used for Cross-Network V1; its docstring describes each.
