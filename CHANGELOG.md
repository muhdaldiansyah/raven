# Changelog

## v0.1.0-alpha.1 (unreleased)

This supervised alpha is pending approval. Rerun the gates against the exact release commit before tagging.

### Supported configuration

- MacBook Air M2, 16 GB, macOS 27.2.1, Python 3.12 or later.
- Qwen3.5-4B Q4_K_M from the pinned `ggml-org/Qwen3.5-4B-GGUF` revision, llama.cpp `b13368`, reasoning off, DFlash off.
- Plain terminal for live release gates. Full-screen regression coverage. Granite 3.3 2B, SmolLM2 1.7B and SmolLM3 3B passed chat smoke checks. Other platforms await live qualification.

### Changes

- **License.** Raven is now licensed under the Apache License 2.0. Added `SECURITY.md` with reporting instructions and an owner activation step, `CONTRIBUTING.md`, issue forms for bugs and model compatibility, and a pull request checklist.
- **Command sandbox.** On macOS, approved commands and project checks can change files only in the workspace and the system's temporary and cache folders, cannot open apps, and cannot read `~/.ssh`, `~/.aws` or Raven's private owner data. Previously only network access was blocked, and `open` could start an app outside the sandbox.
- **Chat templates.** The terminal shows a notice when you choose a GGUF whose embedded chat template no maintainer has read, and marks it in `/status`. A changed template can add hidden instructions to messages. Launch notices, including a runtime or DFlash fallback, now also appear when the model finished loading before your first message.
- **Output ceiling.** `--max-tokens` now bounds every model step, including tool calls. Previously tool-enabled steps could raise the ceiling to 8,192 tokens at a 32K context. A write longer than the ceiling is reported as truncated and not executed.
- **Visible tool scope.** `/status` and `/workspace` show the active tools. Granting a workspace states that reads are standing and that writes, deletions and commands ask first. `/chat` says that content already read stays in the conversation until `/reset`.
- **Memory scope.** `/memory project` names the folder it uses and whether it is the workspace or the folder Raven started in.
- **Model chooser.** `/model` offers **Recommended** (the verified Qwen3.5-4B starter) and **Installed** (every complete GGUF by file name) instead of the Default, Advanced and Custom tiers.
- **Setup.** An explicit `python3 run.py --setup` offers each missing optional package even when Raven is otherwise ready, and declining optional packages no longer stops Raven.
- **Result IDs.** Exact query and calculation results get IDs (`E1`) that later calculations use instead of copied numbers, within a request or across the conversation until `/reset`. Raven substitutes the recorded value, rejects a result whose source file changed, and marks completion unverified when a typed number is not used by any checked operation. Combined totals across files and a typed rate applied to a CSV total now compute exactly instead of failing.
- **Numerical grounding.** When a turn produces exact results, figures in the draft answer must match current results or numbers you typed. Otherwise Raven asks once for a correction, then withholds the draft and marks completion unverified. Answers in these turns are shown when complete rather than streamed. This checks numbers only: it cannot tell whether the model chose the intended calculation or group, and an incidental figure such as a row count also needs a matching result.
- **Operation display.** Operations are a primary part of the transcript in both terminals instead of dim log lines: a green `✓`, amber `▲` or red `✗` mark, the tool, the runtime's own detail, and result IDs in cyan with bold values on an aligned line. Raven's report on the request is a separate colored line after the answer, no longer streamed inside the model's text, and the full-screen transcript keeps both when it redraws. Plain uses the same palette only on a color-capable terminal.
- **Execution reporting.** The calculator uses numbers from the current request. Unresolved operations remain visible after unrelated successes. Mixed read-only evidence can leave completion unverified. A one-shot invocation exits with status 1 for incomplete or unverified work.
- **Custom models with workspace tools.** When a GGUF template shows tools but llama.cpp cannot parse the calls, Raven reads one call per step from the reply text and keeps the call's own text in history. This applies to `<tool_call>{...}</tool_call>` or a bare `{"name", "arguments"}` object or one-item list. Earlier releases sent tools to these models but rejected such calls, and this alpha had blocked their workspace. Calls go through the same validation and approvals. Live on the M2, SmolLM3 3B ran `read_file`, `calculate` and `edit_file`; Granite 3.3 2B rarely chose a tool. Qwen3.5-4B still passed 8 of 8 acceptance gates, because llama.cpp parses its calls as before.
- **Unsupported models.** A template that neither parses nor shows tools prevents workspace generation. When llama.cpp refuses chat with the selected GGUF (HTTP 501), Raven shows the runtime's reason and points to `/model` instead of only the status code.
- **Reflection.** `/reflect` is withheld from help and documentation because workspace tools and memory cannot be open together, so it had no observations to show. The command and its tests remain.
- **Evidence.** Added `tests/acceptance.py` (release gates on a real model), `benchmarks/preserve.py` with 24 conversational and 8 action cases (the preservation comparison), `examples/sales.csv`, standard-library-only CI on Ubuntu and macOS, and a portable Windows subset. Benchmark records include artifact hashes, timing, execution status and fixture evidence. CI actions are pinned to reviewed commits.
- **Tests.** Fixed two interactive UI tests whose local variable shadowed the `errors` module, and made UI and document tests skip with a reason when their optional packages are missing.

### Known limitations

- A model can still propose an unnecessary operation or misinterpret a result. Review the tool record even when the answer looks correct.
- See [Benchmarks](docs/BENCHMARKS.md#preservation-comparison) for every case lost or failed in the preservation comparison.

### Rollback and storage

- No storage format changed. Saved model selections are stored by file name, so earlier Default, Advanced and Custom choices keep working and an older revision can read the same `.raven/config.json`.
- To roll back, check out the previous commit. No migration step is needed.
