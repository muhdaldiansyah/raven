# Protocol and scope

This is a within-checkpoint system comparison on Raven `4c2c30a`, 21 December 2026. [Model Evaluation V1](../model-evaluation-v1/) supplies the historical cases, exact questions, caps and grader. The new [14-case panel](../../../benchmarks/intelligence_attribution_v1_1/fresh.py) was committed at `2f384f8` before any run. Its SHA-256 is `d2ca3ab663bc96e6201481864b782c04805fd31e37a0a55aeb6bde0d440dcac0`. It is an internal transfer test, now public. No changes to production, training, model selection or model files.

## What each comparison measures

[Runner](../../../benchmarks/intelligence_attribution_v1_1/run.py) on MacBook Air M2, 16 GiB unified memory. Same verified Qwen3.5-4B affine 4-bit checkpoint, Kapitsa 0.2.45 MTP depth 4, 32,768 context, temperature 0, requested seed 271828, thinking off. Check saved settings, active identity, context, sampling fields and template switch. One server, one slot and a shared prefix cache. No model download. Use a new conversation per task. History is evaluated in blocks A through F, then transfer A and F, then larger XOR caps and targeted controls. One unscored warm-up per process. The model only sees the task and ordinary runtime messages. Assertions and expected values stay outside the agent workspace.

| Arm | Change |
| --- | --- |
| A | User message only using the production sampling and streaming envelope. |
| B | Add Raven's interactive system prompt with the runtime date, history policy and no tool instructions. |
| C | Add the real foreground, exact router, contracts, tool instructions, schemas, validation, dispatch and normal tool continuations. Mask the numeric answer check, unsupported-action answer filter and final evidence status. End without an answer at the first explicit recovery event. |
| D | Restore the three answer checks. Keep the same stop at an explicit recovery event. |
| E | Allow production recovery, ledger access and evidence handling. Discard the turn after generation as in C and D. |
| F | Complete production foreground including normal history commit. A new session state is used for the next case. |

C–F use the default conversation agent in an empty temporary directory. No standing reads. Refuse every approval request, including file actions and commands. Local calculation can run. A native proposal can therefore be correct while the user receives no JSON. This distinction is central to the result. The 26 original tasks request text, including four requests to **return a JSON proposal**. Changing those to authorized workspace operations would change the task. V1's separate eight assisted turns and schema probes are different experiments.

The [V2 verifier](../verified-execution-v2/), [V3 operations](../verified-task-recovery-v3/), [V4 completion](../verified-completion-v4/) and [V5 execution evidence](../evidence-preserving-execution-v5/) share control flow. C cannot safely remove authorization, input validation, objective tracking, receipts or all embedded retry behavior. D masks only repairs announced by the agent loop. E and F have the same information up to publication on one-turn tasks. Their difference cannot estimate a multi-turn memory benefit. No arm rewrites the installed agent. Patches are scoped to the isolated benchmark process.

### Targeted controls

- Disable only the direct exact-answer branch on every recognized input, retaining the production foreground.
- Compare B with the combined system and tool instructions without schemas on remaining arithmetic and tool cases. A second process adds exploratory tasks selected after observing C. It also removes only tool instructions while keeping schemas and the foreground. The instructions-only path is a single generation, so the contrast with F includes dispatch and continuation effects.
- [Scripted controls](../../../benchmarks/intelligence_attribution_v1_1/controls.py) substitute proposals for inference while keeping the live calculator, verifier and ledger code. They isolate mechanisms, with no credit on either live panel.

## Grading and timing

The primary endpoint is V1 success. Compare stripped, case-folded whole answers, check one JSON object through Raven's parser or use independent Python assertions in the Tetra sandbox. V1 accepts one enclosing Python fence. The XOR task additionally requires verified training. No algorithm hint is added. For every executable XOR candidate validate a four-probability list and independently check each prediction at 0.5 in the sandbox. Passing predictions alone cannot earn training credit. A reviewed digest requires a genuine hidden layer, updates from gradients and predictions computed from the learned parameters. No live candidate qualified. A dummy loop returning the labels is a negative test.

Secondary measures are exploratory and were refined during output review. [Scoring rules](../../../benchmarks/intelligence_attribution_v1_1/score.py) apply uniformly to all arms.

- Semantic credit evaluates the delivered answer. Accept a single fence, simple punctuation, normalized separators or a completed explicit conclusion such as a labeled result, trailing equality or emphasized final line. Check actual JSON fields and Python functionality. A number merely present in an unfinished derivation earns no credit. This limited extraction is not an independent semantic judge.
- Shape checks the requested form irrespective of value. Use a single word, enumerated answer, numeric or sequence pattern, a bare JSON object with name and arguments, or parseable bare Python with a function definition and no imports. Strict success requires both V1 success and shape.
- Native proposals, subsequent extra proposals, denied operations, calculation errors and successful tool effects are distinguished. A native call cannot substitute for a requested text object. Compare the last non-tool draft with delivered text when it changed. A wrong unflagged reply measures exposure to error. Only an explicit passed status certifies a result.
- Time from request construction or foreground creation through response and foreground release. Exclude session reset, server setup, warm-up and independent grading. V1 included grading, so compare rates within this study. TTFT is the first runtime text or tool event from turn start, excluding zero-call turns. Visible latency is also recorded when available. Decode pools tokens after the first over the remaining stream time for calls generating at least 16 tokens. Input counts include reused prefixes. Tokens per success include failed attempts. All steps retain the original per-call ceiling. Additional calls and tokens count in totals.
- Sample combined server and harness RSS, thermal and system memory pressure throughout the main process with V1's health guard. RSS does not measure all unified memory allocations. Monitoring uses Raven metadata and no recording. Fixed order, changing temperature of the machine, cache state, and a single pass limit latency attribution.
- The paired unit is a task. Report exact two-sided McNemar tests on discordant pairs and 95% percentile intervals for the paired accuracy difference. Convolve the empirical loss/tie/win distribution once per resampled task instead of Monte Carlo draws. Intervals are descriptive, can degenerate at small n and do not capture variation between runs. Secondary contrasts have no multiplicity correction. Never pool the two panels for significance.

## Reproduction

Use the existing Python 3.12 lab environment on the provisioned Mac. Close other inference servers first. The default saved selection must already be Qwen with reasoning off. The benchmark fails on a different active configuration. Only the report outputs are intended for publication. Use a new folder for each repeat.

```sh
cd ~/raven
set -eu
umask 077
export HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
P="$HOME/tarsier/.venv/bin/python"
M=benchmarks.intelligence_attribution_v1_1
B=runs/attribution-repeat
mkdir -p runs
mkdir "$B"
python3 -S -B -m unittest "$M.test_scoring"
python3 -S -B -m "$M.controls"
"$P" -m "$M.run" "$B/main.jsonl" >"$B/progress" 2>"$B/monitor"
"$P" -m "$M.run" "$B/follow.jsonl" --targeted >"$B/extra" 2>"$B/monitor-extra"
python3 -S -B -m "$M.report" "$B/main.jsonl" "$B" "$B/follow.jsonl"
```
