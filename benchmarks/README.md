# Preservation benchmark

Does Raven keep what an installed chat model can already do? Run the same scenarios through one model and server, then compare each case across three conditions.

| Arm | What answers |
| --- | --- |
| A | Direct llama.cpp chat with the user messages and that arm's earlier answers |
| B | Raven Plain chat without a workspace |
| C | Raven Plain chat with workspace tools in a disposable folder |

## Reproduce a run

From a Git checkout, follow the [quick start](../README.md#quick-start). Install the runtime and a trusted chat GGUF with `/model`, check that chat works, then exit Raven. Use Python 3.12 or later. The benchmark supports a single-file GGUF in `models/`. It copies the source, installed runtime directories and one model into a temporary folder. Allow disk space for copies on filesystems without cloning. It never downloads a model or changes your selection.

```sh
python3 -B benchmarks/preserve.py --out qualification/smoke --only IF1,MT1,AC2
python3 -B benchmarks/preserve.py --out qualification/reference --hardware "Apple M2, Metal, 16 GiB" --quantization Q4_K_M
python3 -B benchmarks/preserve.py --out qualification/other --model OTHER.gguf --hardware "CPU, GPU, RAM" --quantization Q4_K_M
```

Replace the hardware description, file and quantization with your actual setup. Omit `--model` for the recommended Qwen3.5-4B. Use `python` on Windows. Use a fresh output directory for each run. A chat-only template that reports no tool-call support will produce failed C rows with an explanation and no operations. Report those rows as unsupported alongside A and B. A failed transport or incompatible template cannot measure a model's ability to answer the prompt. The POSIX terminal gates are separate and use `python3 -B tests/acceptance.py --record qualification/acceptance.json`.

## Protocol

- [Cases](cases.json) version 1 contains 24 conversations across instruction following, short knowledge and reasoning, and multi-turn recall. Twelve are in English, six in Indonesian and six in Malay. IF1, SI2, MT2 and MT5 run twice more in each arm. Only the first attempt counts toward the main score.
- Arm order rotates by case. Each scenario starts with empty history, each arm keeps its own replies, and every workspace is fresh. All arms use the same model, template, context, temperature 0, seed 271828, one slot, 2,048 output tokens per step, reasoning off, DFlash off and the profile's prompt reuse setting. No per-case background prefill is requested. Cache contents, generated history and the workspace path can still vary.
- The eight C-only action cases cover arithmetic, CSV grouping, two reads, an edit, a function repair, a prohibition and a denied delete. The runner authorizes only native edits of the designated fixtures in the two edit cases. It never executes the generated Python. Inspect the file checks and operations alongside the answers. The repair check matches source text and cannot establish general correctness.
- The comparison includes the extra input, fitting, policy and tool costs of an actual Raven turn. A new workspace can incur substantial cold prefill cost. Use a repeated, fixed-workspace session to study warm latency. No arm measures a separate generic agent harness.

## Reading schema 2

`summary.json` records the Git commit and dirty flag, SHA-256 of a source manifest and case file, model filename and SHA-256, supplied quantization and hardware, OS, Python, runtime build, profile arguments, context and sampling. A dirty flag requires the matching source changes for reproduction. The manifest hashes the sorted Raven Python files, then the benchmark and acceptance scripts, as UTF-8 lines of relative path, space, SHA-256 and newline.

`results.jsonl` contains one row per scenario and arm. Conversation rows contain per-turn observations. Action rows contain those fields directly. Times are seconds. `ttft_s` measures dispatch through first nonblank visible text, including any tool delay. `seconds` covers the full turn or scenario, excluding loading. `decode_tps` is the last reported generation rate in tokens per second. Multi-step output tokens accumulate, while input tokens describe the final step. Missing metrics are null.

The version 1 text checks remain comparable. Normalization ignores case, emphasis and some punctuation. For equality rules, `exact_match` separately compares the trimmed literal strings. All checks and transport statuses must pass for the conversation score. Read the independent `check_outcome`, `verification`, operations and tool statuses too. A correct reply with an incomplete execution status is flagged separately. Action contradictions fail the action gate. Expected refusal is scored against the denied operation and unchanged file. `possible_false_success` is a limited English phrase screen. Review every action manually for unsupported claims, including negation, omissions and other languages.

For each pair of arms, R counts shared passes, L losses, G gains and F shared failures. Preservation is R / (R + L), null when the denominator is zero. Net change is (G − L) / N. Read the lost and gained cases. There is no estimate of general ability, statistical significance or model ranking here. Long-context tasks, open-ended work, complex coding and subjective quality require different studies.

## Share a result

Use the [model report](https://github.com/muhdaldiansyah/raven/issues/new?template=compatibility.yml) or a pull request. Include the command, publisher and revision, sanitized summary, synthetic rows, failures, skipped cases and any changes to the harness. Check paths, filenames, errors, hardware and generated text before sharing. Never submit a model, personal files, raw terminal logs or local state.

Label the origin explicitly. **Community-reported** means submitted by a contributor. **Repository-maintained** identifies measurements the maintainers ran and recorded. **Independently reproduced** requires a separate rerun with comparable inputs, both records linked and any discrepancies described. Repeats on one machine do not establish independent reproduction. Report regressions by case ID and provide the before and after revisions. Propose scoring changes separately from performance claims.
