# Raven Unified Architecture V1

One checkout runs chat, diagnostics and experiments. Only chat needs the production runtime during normal use. [Validation and measurements](validation.md) cover the M2 migration. [The production design](../../ARCHITECTURE.md) describes the turn, model and authorization contracts.

## Start here

Run from the checkout with Python 3.12 or newer. Use `python` on Windows.

```sh
python3 run.py
python3 run.py --workspace ./examples
python3 run.py "What is 7 times 8?"
python3 run.py -- monitor
python3 run.py --help
```

Run one command at a time. Only an exact first argument matching a command enters a tool. The fourth example sends the literal word “monitor”. Chat and setup keep their previous flags. A workspace grants standing reads within its boundary. Writes and execution still pass through Raven authorization. Lab commands are developer programs launched directly by the operator. They have no chat tool or automatic approval interface. Run them only from a trusted checkout with trusted inputs.

### Observe a running session

In another terminal, run one of the following commands. Unix sockets support one active observer. Without a session filter it waits for Raven and reconnects. Ctrl+C detaches the observer.

```sh
python3 run.py monitor
python3 run.py monitor --verbose
python3 run.py monitor --errors
python3 run.py monitor --tools
python3 run.py monitor --inference
python3 run.py monitor --verification
python3 run.py monitor --performance
python3 run.py monitor --record
python3 run.py sessions
```

Use `/debug status`, `/debug off` or `/debug on` inside Raven. The POSIX default keeps metadata in memory. Set `RAVEN_MONITOR=off` to disable the socket at startup. The monitor never sends instructions to Raven. The schema v1 producer keeps 128 history entries, drops DEBUG at queue depth 224 and caps the queue at 256. Check sequence gaps and drops before inferring absence. TSR001–035 are evidence-based diagnostics with confidence levels. They cannot certify correctness.

`--record` saves metadata under the existing private `~/.tarsier/sessions` directory with 10 MiB parts by default and two backups. Explicitly enable `/debug trace on` and use `python3 run.py monitor --trace` for future sensitive fields. Display and recording are independent. Only `--record-sensitive` requests private recording. Redaction is best effort. Treat even metadata, screen output and derived reports as private. Disable capture with `/debug trace off`. No recordings are moved.

Replace SESSION_ID with a recorded 16-digit hexadecimal ID.

```sh
python3 run.py inspect --session SESSION_ID --turn 1
python3 run.py diagnose --session SESSION_ID
python3 run.py replay --session SESSION_ID --speed 0
python3 run.py report --session SESSION_ID --format json
```

Offline event replay never executes recorded tools or starts inference. For a separate neural comparison, attach with `--record-sensitive`, enable `/debug neural on` before a short greedy, non-thinking text turn and disable it afterwards. Exit Raven before starting MLX. The debugger verifies the installed checkpoint, reconstructs the prompt with inert schemas, and compares up to 32 tokens against retokenized text. It rejects unsupported or insufficient traces. The live runtime provides no comparable activation snapshot.

### Evaluate

```sh
python3 run.py evaluate --help
python3 run.py evaluate v3
python3 run.py evaluate v4
python3 run.py evaluate v4-validate
python3 run.py evaluate v5
python3 run.py evaluate v5-live
python3 run.py evaluate profile runs/profile-01
```

The first three numbered panels without a live suffix use scripted proposals. Read the per-case JSON field `criterion_met` (V3) or `passed` (V4/V5). The CLI preserves historical harness exit semantics. The regression test asserts each offline verdict and count. V4 validation checks the 66-case table. V5 live uses the production foreground and fixed temporary fixtures. Profile compares off and normal modes over 30 tasks each. It accepts explicit arms including verbose, trace and record. These harnesses use Unix process tools and were measured on macOS.

For broader live scoring use `evaluate v3-live runs/v3.jsonl dev` or `evaluate v4-live runs/v4.jsonl new` with a fresh filename under an existing directory. History and protected panels require explicit selection. Never tune on protected results. The [benchmark catalog](../../../benchmarks/README.md) retains historical evidence and scoring. Instrumentation and live evaluation use the same runtime manager as chat.

### Debug and improve offline

Use a separate Apple Silicon environment. The tested machine has 16 GiB unified memory. The existing Tarsier Python 3.12 environment can be reused by setting `P="$HOME/tarsier/.venv/bin/python"`. Alternatively provision a dedicated environment with the [tested package versions](../../../experiments/requirements.txt). Package installation may require network access. Chat never installs these packages.

```sh
python3.12 -m venv .venv
P=.venv/bin/python
"$P" -m pip install -r experiments/requirements.txt
"$P" run.py debug --help
"$P" run.py debug neural-replay --session SESSION_ID --turn 1 --request 1 --layer 0
"$P" run.py debug verify
"$P" run.py debug patch --layer 15 --role clause_1_end
"$P" run.py debug hybrid --max-tokens 2
"$P" run.py debug writesae --help
"$P" run.py debug writesae probe runs/probe-01
"$P" run.py research orientation
"$P" run.py evaluate metrics
```

Use one model process at a time. The default debugger target is the installed Kapitsa Qwen3.5-4B 4-bit directory. Basic probes accept a trusted local `--model` override or `TARSIER_MODEL`. They create fresh caches and record hashes, seed, layer and controls. Patch tests require exact repeat, capture, self-patch and rollback checks. Hybrid independently switches KV, recurrent and convolution state. WriteSAE V13 uses layer 12, head 8 and checks source and model hashes. Conversion requires a separate CPU environment with PyTorch, NumPy and safetensors plus the pinned release files in `runs/wsa-assets`. No conversion or training runs on startup. Use a fresh run directory. Never reuse a historical directory for a new experiment.

Tetra resolves relative paths under `experiments/tetra`. Supply local `artifacts/s0`, `artifacts/he.gz` and the original `runs/B` and `runs/expand` evidence for the V2 split. These can be private local links. The dataset and S₀ hashes live in `pyv2/data.py` and `s0.py`. The macOS worker requires the kernel sandbox before accepting candidate code. Do not run generated programs directly. The judge is a research instrument and cannot guarantee correctness or safe handling of adversarial submissions.

```sh
"$P" run.py research --help
"$P" run.py research s0 A --out runs/repeat/A
"$P" run.py evaluate python-tests
"$P" run.py research data runs/repeat/data
```

A checks native, zero, trained, random and rollback. For the frozen specialization protocol use `research lab` then `research sensitivity` with the same run root. Explicit training commands are `research train runs/repeat H1`, then H2, H3 and J (rank-two LoRA). Keep base weights frozen. Run `evaluate python runs/repeat V`, `research feedback runs/repeat`, then `evaluate python runs/repeat lock` before K. K2 is conditional on the original expansion rule. Use `evaluate report runs/repeat` for paired gains, losses and uncertainty. Development, validation, explored and reserved IDs remain separate. No adapter is selected for chat.

## Dependency boundaries and migration manifest

| Subsystem | Source → current location | Decision and interface |
| --- | --- | --- |
| Core | Raven agent, chat, owner → unchanged | Session, goals, turn evidence, context and optional memory stay on the production path. |
| Runtime | Raven engine, models, setup → unchanged | One managed server, explicit settings, streaming, cancellation, rollback and llama.cpp fallback. |
| Tools | Raven tools, agent registry, authorization → unchanged | Validate proposals, authorize dispatch, verify effects. Recovery rejects raw markup and permits one bounded retry before effects. |
| Observability | Raven telemetry and observations → unchanged producer. Tarsier neuraldb/live → raven/observability | One-way v1 events. Standard library observer, recording, provenance, profiling, replay and diagnostics. |
| Neural debugger | Tarsier neuraldb/cli, engine, hybrid, e1/e2, receiver, m6/m7 and reports → raven/debugger. neuraldb/writesae → raven/debugger/writesae | Independent MLX process. Only explicit neural replay crosses from the recording reader into MLX. |
| Evaluation | Raven benchmarks, Tarsier tests and Tetra pyv2 → benchmarks, tests/optional and experiments/tetra/pyv2 | raven/lab.py dispatches fixed commands. V3–V5 reuse existing panels. Tetra retains paired statistics, sandbox and frozen evaluator hashes. |
| Improvement | Tetra run, s0, monitor, feasibility, pyv2/train and controls → experiments/tetra | Optional experiments only. WriteSAE reuses Tetra health and state checks. The S₀ source pin was updated only for checkout-relative model location. |

Chat imports no lab, observer reader, debugger or training package. The CLI routes before importing the app. MLX work takes the same exclusive workspace lock as production. Tetra retains separate V1 and V2 workers because assertion classifications and sandbox probes changed. Its health monitor samples MLX allocation and machine pressure separately from live application telemetry. Windows retains chat and portable checks. Unix observation and Apple-specific experiments have no Windows qualification.

## Provenance and limits

| Repository | Pinned revision | Treatment |
| --- | --- | --- |
| Raven | 7c6656f3fb76e967b4a686e65d531a4b8fe61b6f → 01adefcaa37ecf9b5f0e6a3d522154f56ca369e4 | Preserve the original local recovery commit, single-file constraints and tests. |
| [Tarsier](https://github.com/muhdaldiansyah/tarsier/tree/d8cc0c3000d3bf421f7007c6ef57285f7f86e22b) | d8cc0c3000d3bf421f7007c6ef57285f7f86e22b | Selective source import. Observer commit 95647bc. |
| Tarsier research/writesae-v1 | ba375a3396120418b0e63dabbd484063aad6c055 | V13 implementation and tests in 4fb2902. Original protocols and negative results remain in docs/research/writesae-v1 at this private ref. |
| Tetra research/python-specialization-v2 | cc54ed7f23b7862dd394d0cf0aac848cb810908b | Source snapshot in 4fb2902. Original S₀ V1 and Python V2 protocols live under docs/research at the source ref. Unified dispatch in 667c02f. |

The source repositories and verified all-ref Git bundles preserve authorship and complete research history locally. Restore into a fresh directory with `git clone --mirror PATH.bundle restored.git`. Private runs have separate archives. Keep runtime installations, model weights, session data, raw completions, unpublished histories, checkpoints and datasets outside public Git. See [notices](../../../THIRD_PARTY_NOTICES.md).

Historical Tarsier V2–V11.2 policy searches, calibration runs, viewers and M8-specific drivers remain pinned in Tarsier. They depend on version-specific run layouts and derived artifacts. Porting them without replaying those protocols would leave unqualified interfaces. Tetra's old-worker audit relies on its original Git objects. Preserve it there. Neurons and qwen3.5-4B remain independent references. Otter needs no repository.

V13 activation availability and successful interventions did not establish better reasoning. Tetra's ten-task pilot scored native 5/10, local S₀ 5/10, targeted LoRA 3/10 and random control 6/10. Lower loss did not establish transfer. These historical findings do not justify deployment. Execution success alone cannot establish correctness.

The next milestone is Raven V6, Autonomous Coding, Verified Goal Completion & Regression-Free Debugging. Use verified artifacts and the existing panels to test stopping, preserving the best source, regression detection, rollback and functional checks. No V6 behavior is enabled here.
