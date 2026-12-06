# Iteration 001 — practical inference runtime assessment

**Status: incomplete; live experiments blocked by admission.** This is a checkpoint, not a completed comparative qualification. Started from Raven `0a1605c` on 2026-12-06 at approximately 09:02 UTC; the eight-hour limit has not been exhausted. INV Iteration 070 `850dab6` supplied prior compatibility findings and did not itself complete live CCRQ testing. No PIRA inference calls have occurred.

The [frozen workload](workload.json) has 16 practical English and Indonesian prompts. [Methodology](methodology.md) defines separate Track A (AtomicChat Qwen4 GGUF) and Track B (Qwen3.5-4B MLX) controls and a runtime-specific admission method. The method uses no fixed INV 6.593 GiB preflight ceiling. Raven production code was unchanged.

| ID | Candidate | Current disposition | Evidence and next step |
| --- | --- | --- | --- |
| R00 | Kapitsa | RESOURCE_BLOCKED | Historical 3.43 GiB process footprint, 4 GiB reserved plus 1 GiB headroom. Verify controls and measure through Raven if host admission passes. |
| R01 | BigMoeOnEdge | RESOURCE_BLOCKED | Historical AtomicChat run supports 6 GiB host increment reservation. Screen 3072, 2560, 2048 and 1536 MiB cache sizes only after admission. |
| R02 | Magnitude | INCOMPLETE | Prepared; no locally measured upper bound for incremental footprint or proven controlled Raven session. |
| R03 | MoEShift | INCOMPLETE | Built at `dc0ad80e631a`; no locally measured upper bound or proven controlled Raven session. |
| R04 | llama.cpp / qwen4-mac | INCOMPLETE | b13024 prepared; no locally measured upper bound or proven controlled Raven session. |
| R05 | Strata | COMPATIBILITY_BLOCKED | INV 070 found the existing AtomicChat GGUF incompatible. See its frozen matrix for Track B limitations. |
| R06 | NVSpool | MODEL_ASSETS_REQUIRED | INV 070 found Track A unsupported; compatible alternative model weights were not authorized. |
| R07 | oMLX | MODEL_ASSETS_REQUIRED | Native MLX requires alternative weights; INV found its external GGUF route requires DFlash, conflicting with controlled settings. |
| R08 | WarpGrid | MODEL_ASSETS_REQUIRED | Track A GGUF unsupported; compatible alternative weights were not authorized. |

The initial observation showed normal pressure, unchanged swapouts and a peak native footprint of 9.199 GiB. The largest sampled native footprint plus the planned runtime allowance and margin came to 14.199 GiB for Kapitsa and 16.199 GiB for BigMoe, exceeding the 13 GiB host ceiling. The first loop took 60 seconds but its first-to-last sample span was only 58.895 seconds, so that observation is not a complete 60-second admission window. A corrected observation is saved separately in `evidence/host-window-verified.jsonl` and `evidence/admission-verified.json`. No process was stopped or modified to change host conditions. The predicted totals are conservative admission estimates, not measured runtime peaks and not guarantees.

Kapitsa's local help documents `--dflash none --spec 0` for disabling speculation, and `--disk-cache 0` for disabling its SSD prefix cache; both still require live confirmation through Raven before claiming controlled behavior. Its default managed launcher uses a different optimized configuration and remains unchanged. Existing Raven transport verifies the requested model identity, streaming protocol and reported token counts; actual provider compatibility is unmeasured.

All 15 files in the existing Qwen3.5-4B Kapitsa pack matched their INV 041 recorded hashes. The Kapitsa binary matched its prior SHA-256 `9d1059325468c8f7fb40a33f679228678ea77a0593f4b507439de3585a83391a`. INV 070 previously verified the AtomicChat shards and BigMoe binaries; reverify immediately before any launch. The other prepared binaries must be compared to trustworthy manifests and their dependent libraries recorded before use. No additional model weights were downloaded.

The existing regression suite passed 35 tests using `python3 -B -m unittest discover -s tests`. The frozen files match `evidence/freeze.sha256`. No empirical PIRA answer quality, readiness, latency, TTFT, throughput, I/O, streaming reliability, runtime allocation or repeatability is available. No candidate can yet be ranked as the best everyday runtime, fastest, most memory-efficient, or fallback on PIRA evidence. Preserve the existing default until real comparison supports a change.

Resume by checking host conditions afresh, then verify assets and implement a continuously guarded, experiment-owned launch and Raven workload runner before starting any server. Apply the frozen safety criteria; stop on violations and continue feasible candidates. Do not alter Agent 2 or start Iteration 002.

The corrected observation contained 61 samples spanning 60.015 seconds. Native footprint peaked at 9.178 GiB; its spread was 45.83 MiB, compressor spread was 0.078 MiB, swap remained 427.88 MiB with no new swapouts, pressure remained normal, and no model process or known model port was observed. The projected totals were 14.178 GiB for Kapitsa and 16.178 GiB for BigMoe. A separate AC check showed AC power during the observation period. The offline [memory budget checker](admission.py) rejects both observations for those candidates. It does not authorize launching and requires independent verification of all other admission conditions. Three regression tests for its decisions passed.
