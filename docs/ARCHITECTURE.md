# Architecture

How Raven is put together, and the contracts that hold it together.

- [Overview](#overview)
- [Module map](#module-map)
- [A turn, step by step](#a-turn-step-by-step)
- [Conversation context](#conversation-context)
- [Inference runtime](#inference-runtime)
- [Verification](#verification)
- [Owner data format](#owner-data-format)
- [Development and testing](#development-and-testing)

## Overview

Raven is a Python application with no required third-party Python packages. One process owns the terminal, the conversation and at most one local inference server bound to `127.0.0.1`: a llama.cpp `llama-server` with its web UI disabled, or Kapitsa for the Default on Apple Silicon. Everything Raven can do beyond generating text runs as ordinary Python code that the model can only *propose*; Raven validates, authorizes, executes and verifies each proposal itself.

```mermaid
flowchart LR
    U([You]) --> T[Terminal<br/>full UI or Plain]
    T --> C[Conversation context<br/>fit · compact · recover]
    M[(Opt-in memory<br/>local SQLite)] -. records .-> C
    C --> L[Local model<br/>one llama-server or Kapitsa on 127.0.0.1]
    L -- reply --> T
    L -- tool proposal --> V[Validate<br/>arguments · target · workspace]
    V --> A{Authorize<br/>grant or y/n}
    A -- approved --> X[Execute<br/>deterministic handler]
    X --> K[Verify<br/>freshness · reopen · checks]
    K -- observation --> L
    K -- operation report --> T
    P[Paired Ravens<br/>Iroh, encrypted] <--> T
    P -. stateless request · no tools .-> L
```

## Module map

The entry point is `run.py`. The parser in `raven/cli.py` handles help and argument errors before loading the application. For a valid request, `raven/app.py` checks setup, chooses an interface and opens a managed session or a single request.

| Responsibility | Where to start |
| --- | --- |
| Setup | `setup/readiness.py` checks what is missing. On-demand setup and the manual installer share the verified downloads and installation steps in `setup/provision.py`. Pinned assets are listed in `setup/assets.py`. |
| Model selection and startup | `models/registry.py` discovers complete models. `engine/server.py` launches one local server and returns the profile used to start it. `engine/profiles.py` holds the runtime profiles. `models/manager.py` coordinates interactive requests, background preparation, switches and rollback. |
| Conversation | `chat/history.py` defines immutable records. `chat/session.py` owns the archive. `chat/turn.py` fits the next request, including any active tool schemas. `chat/compaction.py` and `chat/recovery.py` summarize and recover older exchanges. |
| Owner state | `owner/store.py` keeps the private SQLite profile. `owner/console.py` handles owner commands, retrieval and session preferences. `owner/goals.py` runs bounded checks. `owner/drafts.py` turns `Raven, …` requests into reviewable drafts. |
| Peers | `peers/console.py` routes `/online`, `/friends`, `/offline`, compatibility aliases (`/talk`, `/leave`, `/invite`, `/add`), recipient lists, and isolated AI replies. `peers/discovery.py` runs signed stdlib UDP LAN discovery. `peers/pairing.py` implements commit-then-reveal SAS pairing. `peers/node.py` owns the Iroh endpoint, identity reconnection, contacts, consent, rate limits, and loop-bounded AI requests. `peers/network.py` runs the asyncio loop and `peers/store.py` stores local identity, optional LAN hints, and human chat history. |
| Terminal | Both interfaces use `InteractiveSession` and `Foreground` in `tui/foreground.py`. The full terminal sends generation to a worker. The owner handles approvals and commits a reply after the worker finishes and the server is idle. `tui/plain.py` is the dependency-free fallback. |
| Local tools | `agent/tools.py` defines the available tools and their arguments. `agent/registry.py` validates proposals, checks authorization and records effects. `agent/read_validation.py` checks reads against the request. `agent/loop.py` manages continuations and verification within one turn. `agent/workspace.py` bounds native operations to the workspace or a separately approved target. |
| Web | `chat/web.py` and `chat/web_sources.py` run the approved `/web` lookups. |

Keep new tool implementations separate from their schemas. Handlers receive validated arguments and a `ToolContext` supplied by Raven. Use `Workspace` for file access. Test denials and cancellation as well as successful execution.

## A turn, step by step

Before model generation, `agent/exact.py` can answer a complete arithmetic expression or explicit list, date or score selection in ordinary chat. It uses the existing decimal parser and calculator with no workspace access. Extra instructions, attached evidence or unsupported wording keep the normal path.

For a small set of explicit file requests, `agent/contracts.py` binds the literal source and optional destination after fitting the turn. It requests a code read or grouped sum, or a read, optional calculation by evidence ID and one approved text creation. The existing dispatcher checks permissions and records each step. Approximate path lookup is disabled for these requests. Raven rechecks the source fingerprint before publishing and verifies the destination. A failed dependency ends this path as incomplete. General model turns still follow the sequence below. See the [matched V3 evaluation](research/verified-task-recovery-v3/README.md).

The [V4 completion checks](research/verified-completion-v4/README.md) preserve explicit literals and format calculated values without parsing an arbitrary model answer. Flat TXT fields can supply one or two approved creates. Each create consumes the same source fingerprint. A supported summary request permits one source read and one create. If the model returns text after reading without the requested write, Raven can ask once for that missing create. It rejects a repeated read, another target and overwrite. Broader compound destination tracking can flag missing work but cannot initiate a write. Verification of saved bytes does not establish the accuracy of an open-ended summary.

1. **Fit.** `chat/turn.py` builds the request from the session instructions, any memory records you opened, recent exchanges, a summary when needed, and the exact current prompt, counted with the active model's tokenizer.
2. **Generate.** One foreground generation streams to the terminal. On a tool-capable terminal session, the model may propose a tool call instead of, or before, answering.
3. **Validate.** The registry checks the proposal's arguments and the workspace boundary. Reads are also checked against the request: explicit prohibitions, clear target mismatches, and instructions that came from untrusted data are rejected, and the model may revise a rejected read up to twice per turn.
4. **Authorize.** Reads require approval unless covered by a standing directory grant. Writes, deletes, shell commands and project checks wait for your `y` or `n`. Declining ends tool use for the turn.
5. **Execute.** Deterministic handlers do the work: file operations through `Workspace`, CSV queries and arithmetic with decimal evaluation in Python.
6. **Verify.** Changes are checked for freshness and exact matches before they are published, documents are reopened and compared, and Python checks and declared project checks run (see [Verification](#verification)).
7. **Report.** The bounded observation returns to the model for a continuation, and Raven reports observed edits, check results and anything unverified separately from the model's explanation.

Exact numbers returned by `query_csv` and `calculate` become session results with IDs (`E1`). Each records its value, the fingerprint of every file it came from and a label built only from validated parts (column or aggregate, row number, path, expression). The model passes IDs and Raven substitutes the values after rechecking the file fingerprint. Earlier results are named by label, never by value, beside the current request, outside history and compaction. Numbers the person typed must be consumed by checked operations across the whole request, so a CSV view may leave a typed rate for a later calculation. `--csv` and `--csv-calc` keep the stricter per-view rule.

CSV evidence keeps the query, measure and text group keys separately from the prompt label. Calculation evidence keeps parent IDs. Recipe replay stops if group identities or their order change. Group text stays untrusted. During answer verification, `agent/claims.py` checks explicit label–amount pairs, common comparisons and percentages at their displayed precision. A lone separator with three trailing digits can be ambiguous. Matching an amount alone does not prove the query answered the question.

For a complete list of simple grouped sums, Raven can rebuild mismatched pairs and check them again. Otherwise one numerical repair can use the existing read and calculation tools, with the same permissions, time and step limits. It cannot run commands or modify files. A repeated unsupported answer is withheld. Direct file creation requests with literal targets are checked against successful file effects. This covers a limited grammar. See the [matched evaluation](research/verified-execution-v2/README.md).

When a request number remains unused and a grouped view returns 2–11 rows with just one numeric field, a `SUM`, Raven shows the model each total's ID in its cell. IDs follow the checked row order even when values repeat. The terminal still shows the values. The model chooses whether to use the suggested sum of all returned IDs. Parentheses can group any part of a calculation, at any depth, for example `E1 / (E1 + E2) * 100`. Raven checks grounding and the 12-operand limit across the whole expression and records each parenthesized intermediate and the final result with their respective source fingerprints.

The turn tracks failed operations by tool and submitted arguments. An identical successful retry clears that failure from the outstanding set. The ledger keeps both attempts. Unresolved mutations, denials and missing requested reads take precedence over unrelated successes. Mixed read-only evidence or an inapplicable calculation can leave completion unverified. The model cannot clear a failure by saying it succeeded. The terminal buffers the next reply while failures are outstanding. Ordinary chat bypasses the tool loop.

In conversational CSV queries, Raven expands `SELECT *` to the validated column names before applying the usual eight-field limit and checking the whole view. Calculations with too few current operands and no result IDs share a retry limit even when the proposed numbers change. At a forced stop, Raven skips generating a report when the evidence already requires a fixed failure message. Unused request numbers still leave completion unverified even if project checks pass.

Memory records, web results and peer messages enter the model only as data. They cannot authorize an action, and generated text is never dispatched as a command.

## Conversation context

Raven keeps an in-RAM archive of up to 4,096 completed exchanges and 8 MiB of original UTF-8 dialogue. The verified Default has a 32,768-token context. Ora 20/20 uses 4,096 tokens and other models use 8,192. Raven fits each request with the active model's template and tokenizer, budgeting for the reply and a 256-token margin. The request includes recent originals, a summary when available, and the exact current prompt. Each turn can attempt one compaction when needed. Compaction preserves the originals, and lexical recovery can temporarily bring back relevant archived text. When context cannot fit or the archive is full, Raven reports the limit.

During compaction planning, Raven reuses exact counts of identical conversation suffixes within that plan. It verifies the proposed summary and independently fits the complete request before publication. The summarizer receives JSON without extra separator spaces. When older exchanges share a long identical prefix or suffix, the summarizer can receive that text once with each distinct part in order. Raven counts the alternative with the active tokenizer and uses it only if smaller. Generated summaries can omit details or miscount repetitions. Keep important facts in reviewed records.

The foreground selects a scope for each turn using [routing rules](../raven/agent/routing.py), the active session and earlier evidence. Closed calculations can finish locally. Conversation and structured examples omit tool schemas. File analysis, edits and execution receive subsets of the registered tools. Ambiguous workspace continuations can retain full scope. Tool dispatch still checks registry policy and approvals. Kapitsa prepares the ordinary chat prefix when tools are optional. Monitor metadata includes the route reason, selected tool names and system character count. See the [measured tradeoffs](research/adaptive-routing-v6/README.md).

On the default model V6.0.1 keeps request-specific JSON signatures beside the question when temporary references are available. A small set of explicit read, create, copy and command contracts can avoid changing the model prefix entirely. They still use the authorized registry and execution ledger. Copying a previous exact read requires the same committed turn and a separate write approval. See [V6.0.1 measurements and limitations](research/cache-prefill-v6-0-1/README.md).

An ordinary chat turn uses one foreground generation. Tool proposals can occur during that generation and may need a continuation after execution. Active tool schemas consume context. A session configured to confirm reads can keep up to three observations per turn from authorized file reads, CSV results, or arithmetic. It keeps complete results up to 512 UTF-8 bytes and summaries for larger results. Treat these as historical snapshots and request a fresh check for current values. Where the runtime supports reuse, Raven prepares the next prefix in the background and waits for the server slot to become idle before dispatching the next turn.

Completed turns stay in memory across a model switch and are revalidated with the new tokenizer.

## Inference runtime

| Model and host | Runtime | DFlash |
| --- | --- | --- |
| Verified Default on Apple Silicon with macOS 14 or later, reasoning Off or On, runtime Auto or Kapitsa, and Kapitsa with its verified model installed | Kapitsa 0.2.45 with MTP depth 4 by default. Auto can fall back to llama.cpp. | Coding uses DFlash tree with the verified MLX draft. Auto next tries llama.cpp DFlash. |
| Verified Default on Apple Silicon with the verified optimized runtime | `b13368` (llama.cpp v1.2.0) with Metal Flash Attention | Optional with reasoning Off and a verified draft |
| Verified Default when the optimized runtime is unavailable or on other hosts | `b13041` | Unavailable |
| Verified Ora 2.6 bpw on Apple M2 16 GB with the local filter installed | `b13368`, 20 CPU / 20 Metal expert layers | Unavailable |
| Other models, including the standard `qwen4exp` profile | `b13041` | Unavailable |

Every other platform, including Windows, stays on `b13041`: llama.cpp v1.2.0 publishes no macOS x86_64 build, and Ora's replies changed under a newer runtime. Friends messaging between a Mac and a Windows PC does not depend on matching llama.cpp builds. Distributed RPC inference is retired; if it is ever restored from history, both ends must run the same build, which is `b13041` on Windows.

Raven uses the loaded GGUF's chat template. It reads the effective context and explicit capability flags from llama.cpp `/props`. Missing flags remain unknown. When `supports_tool_calls` is false but `supports_tools` is true, the template shows the tools to the model and llama.cpp cannot parse its calls. Raven then reads one call from the reply text: exactly `<tool_call>{"name": ..., "arguments": {...}}</tool_call>`, or that object alone or in a one-item list. Such a call is kept in the step history as the model's own text, because such a template can drop an assistant message's `tool_calls` (SmolLM3's does). A template that reports neither blocks interactive and one-shot workspace generation. Advertising tool support cannot establish that a model chooses valid calls. Raven validates every call before dispatch, whether llama.cpp or Raven parsed it.

**Kapitsa.** Raven starts `kapitsa serve` on its pinned model folder (`models/kapitsa/`) with one slot, 32,768 tokens, no SSD cache, no update checks and its own `KAPITSA_HOME` in `.raven/kapitsa/`. Kapitsa has no `/props`, `/slots`, `/tokenize` or `/apply-template`. Raven reads the served model and the context Kapitsa fitted from `/v1/models` and ignores the catalog's inactive entries. It counts tokens with `/v1/messages/count_tokens`, which matched chat `usage.prompt_tokens` in 6 of 6 checks with and without thinking and tool round-trips. Every request carries `chat_template_kwargs.enable_thinking`. After a cancel Raven checks only `/health`: Kapitsa stops a request when its client disconnects and queues the next one behind it, while any request that waits for the slot would replace its cached conversation. A Kapitsa failure after readiness is handled like any server failure; Raven does not switch runtimes during a session.

**Runtime selection.** `ModelSettings.runtime` is `auto`, `kapitsa` or `llama.cpp` and is saved only when it is not `auto`. `engine/server.py` tries Kapitsa and then llama.cpp for Auto, and only the selected runtime otherwise. A startup failure (missing or non-executable binary, failed verification, process creation, timeout, exit before readiness, wrong model identity or capacity) is reported in one line. Raven removes the failed server's registration and starts the fallback on a new port. A cancel is never treated as a failure. Each runtime verifies its own draft before use. Kapitsa verifies the MLX package and, for Coding, its bundled draft’s config and weights. It disables the unused MTP head in Coding mode. A successful Kapitsa launch skips hashing the GGUF. If neither DFlash path works, Auto retries in General mode and keeps the saved Coding preference. `Identity` names the logical model, the runtime, the checkpoint and the decoding of the server that started. `/status`, the switch message and performance records use it, so a fallback is never reported as Kapitsa.

**Throughput.** The footer's tok/s is decoding only: tokens after the first, divided by the time from the first to the last. llama.cpp reports it (`timings.predicted_per_second`). Kapitsa's stream reports only `prefill_ms` and speculative verification cycles, so Raven times the arrival of generated tokens and shows a rate from 17 tokens up. A tool turn adds every step's decoded tokens and decode time; prefill and tool execution are excluded.

**Workspace history.** With the Default and standing workspace tools, Raven labels the first short requests as `Prior user statement`. It stops adding labels at the first request over 512 characters or the ninth exchange, keeping the earlier labels stable. At context pressure Raven tries the complete history without labels before compacting. Compaction always works from the original exchanges.

**Kapitsa prompt reuse.** Kapitsa saves a checkpoint at the end of a request's messages and prepares completed replies while idle. Its [history prefill](https://github.com/nace-ai/kapitsa/blob/v0.2.45/src/engine/engine.cpp#L5143-L5257) uses the messages it received. Adding a history label or removing temporary references (including result IDs, private records and recovered evidence) changes the query prefix. In those cases Raven fits the whole next prefix, then ends a disposable one-token warmup at the historical query. The next turn can process the latest reply with the new question. This can reread a long history if no earlier checkpoint matches.

Raven keeps a digest of the warmup request. While the manager still owns the same Kapitsa worker, an identical preparation can reuse its work. If a follow-up arrives during preparation, Raven fits the actual context and compares the request through the archived query, including the system prompt, tools and runtime settings. A match lets that prefill finish within the foreground deadline. Cancellation, a mismatch or compaction stops the worker. Raven still checks the server before dispatch and fits temporary references afresh.

**Kapitsa timing limits.** Per-request decode time and the cumulative draft counters exist only in Kapitsa's authenticated `/engine/events`. Its key is not written when `.raven/kapitsa/run/default.sock` exceeds the 104-byte Unix socket path limit, so Raven does not depend on it. Kapitsa 0.2.45 reports no drafted, accepted or rejected token counts.

Raven manages one loopback server per installation and cleans it up on exit. It stops the old server before a model switch and saves the choice after readiness and identity checks. A failed or cancelled switch tries to restore the prior model. The standard `qwen4exp` profile uses mmap and CPU decoding. Both Ora profiles refuse startup when macOS reports elevated memory pressure.

**DFlash known limitation.** With `b13368`, llama-server warns at DFlash startup that the draft has no RoPE sections while the target uses M-RoPE, and falls back to `[64, 0, 0, 0]`. A smoke check on the M2 produced byte-identical replies and unchanged decode speed versus `b13171`; broader DFlash output equivalence under `b13368` is not qualified.

### Ora startup filter

On the reference M2, Raven verifies the local filter, b13368 executable, pinned libraries and both GGUF shards before starting the 20/20 server. It uses the same verified private copy of the filter for a version probe and the server. The library path only enters those child environments. Raven removes the temporary copy on shutdown. The filter skips the first 11,868,602,656-byte WILLNEED hint for the named first shard. It forwards small hints, RANDOM advice and subsequent calls. An unexpected first hint of 10 GiB or more aborts loading. Raven verifies one skip and 4,096 context tokens before accepting the server. PLE stays on the CPU with lazy loading. The server skips its built-in load-time warmup. In interactive chat Raven prepares the conversation prefix while the user types and requests reuse of that prefix in the active slot. Ora keeps up to four context checkpoints. Optional tool definitions stay out of the background request, and foreground routing still selects tools for the actual question. Required workspace schemas remain in preparation. With `RAVEN_ORA_WARMUP=64`, the first ordinary Ora prefill uses the local template and tokenizer to send at most 64 prefix IDs to `/v1/completions`. Foreground chat still uses `/v1/chat/completions` with its full context. An early submission cancels the short prefill and confirms slot release before dispatch. The server-wide prompt cache default stays off and Raven keeps `--cache-ram 0`.

The optional library is a local build artifact. From the Raven root on the reference Mac (AppleClang 21.0.0.21000101), build with the command below. Compare the digest to `_FILTER_SHA256` in `raven/engine/ora.py` before starting Raven. A different toolchain can produce a different binary. Raven rejects a mismatched library. Moving the library out of `bin/` while Raven is closed restores the standard CPU profile on the next launch.

```sh
/usr/bin/clang -O3 -Wall -Wextra -Werror -dynamiclib raven/engine/ora_startup.c \
  -install_name @rpath/ora-b13368.dylib -o bin/ora-b13368.dylib
shasum -a 256 bin/ora-b13368.dylib
```

### Ora direct prefill

On this same verified profile, Raven loads an optional second library from `bin/ora-prefill-b13368.dylib`. It verifies the SHA-256 of the bytes copied to a private directory and requires a load marker from both the version probe and the running server. An absent library keeps the original transfers. A failed check stops startup. Use `RAVEN_ORA_PREFILL=0 python3 run.py` to bypass only this extension. No other profile loads it.

`raven/engine/ora_prefill.cpp` wraps the b13368 expert copy callback for one scheduler copy with the MoE cache disabled. llama.cpp still selects the experts and padding. For a multi-token `MUL_MAT_ID` split from host weights into the shared Metal allocation (`MTL0`), the wrapper collects disjoint uploads on the callback thread. It synchronizes prior GPU readers, then four GCD jobs write the original byte ranges through the synchronous GGML setter. All jobs finish before the callback returns. Unexpected uploads cause an ordered replay through the original API. The first completed direct transfer emits a single `raven-ora: direct prefill active` server log marker. The status label only confirms loading.

For a local build, set `L` to a clean, trusted llama.cpp checkout at the revision below. The reference build uses Apple clang 21.0.0 (clang-2100.4.1.1). From the Raven root, build in a new directory, compare the digest with `_PREFILL_SHA256` in `raven/engine/ora.py`, and run the native test against the verified b13368 installation. This exercises the shared Metal setter, padding, fallback, exceptions and single-token bypass.

```sh
set -e
test "$(git -C "$L" rev-parse HEAD)" = 7b923e60af99239b876f33c192b736623ab573cf
git -C "$L" diff --exit-code HEAD -- ggml/include
out=$(mktemp -d)
lib="$PWD/bin/llama-b13368"
/usr/bin/clang++ -std=c++17 -arch arm64 -mmacosx-version-min=14.0 -O3 -Wall -Wextra -Werror \
  -fblocks -dynamiclib -undefined dynamic_lookup -I"$L/ggml/include" raven/engine/ora_prefill.cpp \
  -install_name @rpath/ora-prefill-b13368.dylib -o "$out/ora-prefill-b13368.dylib"
shasum -a 256 "$out/ora-prefill-b13368.dylib"
/usr/bin/clang++ -std=c++17 -O2 -Wall -Wextra -Werror -fblocks -I"$L/ggml/include" tests/ora_prefill.cpp \
  -L"$lib" -Wl,-rpath,"$lib" -lggml-metal -lggml-base -o "$out/test-prefill"
"$out/test-prefill"
```

With Raven closed, install a matching build using `cp -n "$out/ora-prefill-b13368.dylib" bin/`. The library stays local to the installation. No llama.cpp binaries need to be replaced.

### Performance decision

**FROZEN** · `FREEZE_PERFORMANCE_OPTIMIZATION`

Everyday performance is sufficient on the reference MacBook Air M2 with 16 GB unified memory.
Raven retains two P0 changes. Cancellable SHA-256 verification reuses one buffer while hashing every byte.
Ora can reuse an identical completed preparation within the same session epoch and runtime after confirming slot idleness.

The verified setup used Python, Qwen4-35B-A3B Ora 2.6 bpw and an independent llama.cpp b13368 server.
It used a 20/20 CPU/Metal expert split, four CPU threads, 4096 context tokens, F16 keys and values, and LOW thinking.
Direct Metal prefill, lazy PLE, filtered prefetch, prefix reuse and background prefix preparation were enabled.
MTP, additional expert streaming and adaptive logit bias were off. Other models and platforms retain their own defaults.

Limited historical observations include 15–18 tokens/s in short chats, 13.41 tokens/s in sustained control
and about 19.40 s for manager startup. Time to first token was 119–227 ms for identical warm replays
and 723–1102 ms for observed follow-ups with background preparation. Raw follow-up prefix reuse was about
93–94%. Median time to visible content was 1491 ms for the compared follow-ups (turns 2–3).
Additional swap was 0 MiB at sample points, although memory pressure interrupted some runs.
These observations give no performance guarantee.

Research remains available in Git, including the reports under `docs/research/` at these revisions.

- `experiment/raven-performance-p0-v1` — instrumentation `5c5120c`, implementation `b7459ce`, evidence and report `8544395`.
- `experiment/rust-raven-v1` — prototype, measurements and report `8f21b86`.

There is no active performance backlog. Rust migration, parallel or persistent verification, residency and SSD work,
adaptive prefill or reasoning, alternative quantization, speculation, kernel tuning and throughput campaigns are deferred.
Reopen only on explicit request, a regression, a concrete daily-use problem or a correctness or stability need.
Bug and security fixes, features, maintenance, compatibility work and necessary regression checks continue normally.

## Verification

Raven checks exact matches and file freshness before publishing a change. If a file uses only Windows line endings (CRLF) and neither edit argument contains a carriage return, `edit_file` converts LF to CRLF in both the search text and replacement before matching. Mixed endings and explicit carriage returns keep literal matching. Indentation still has to match exactly. This rule leaves whole-file writes and piped edits unchanged.

Raven reports observed edits, check results, and unresolved verification separately from the model's explanation. Python syntax is checked without executing the source. Static name checks use the optional Pyflakes 3.4.0 that setup installs in `.raven/`. An `allowed_imports` list can check absolute imports against the standard library and listed top-level packages.

### Project checks: `.raven-verify.json`

To run project checks after a matching edit or write, put a declaration in the workspace root as `.raven-verify.json`.

```json
{
  "command": "python3 -m unittest discover -s tests",
  "paths": ["src/*.py"],
  "timeout_seconds": 15,
  "output_bytes": 4096,
  "report": "exit",
  "acceptance": "observe"
}
```

`paths` uses case-sensitive workspace-relative globs. Checks have a per-run timeout of up to 120 seconds within the turn budget. `report` can be `exit` for exit codes or `json` for a `checks` object with stable names and `PASS` or `FAIL` values. JSON reports can include declared `measurements` with a direction and tolerance.

`observe` runs against the live workspace before and after publication, so it can run multi-file tests. `reject_regressions` runs standalone checks in temporary directories containing only the target when present. It rejects newly introduced static errors or measured regressions and can publish when verification is inconclusive. Repeated rejections can end tool use. Staged JSON checks can reuse rejection evidence with current authorization, matching supported launch conditions, and a `cache_inputs` declaration that covers all verifier inputs beyond the staged file.

Each baseline and candidate pair requires separate authorization; see [Security](SECURITY.md#project-verification-commands).

## Owner data format

The local profile uses SQLite schema version 1. The owner table holds a random local UUID. Records are ordered by increasing integer ID. Each revision has a scope (personal or absolute project path), kind, normalized topic, value, source, creation time with UTC offset, previous revision ID and status. Revisions are either current or superseded. Unreviewed scopes are kept separately. Deleting a current record removes its revision chain. The UUID identifies a profile and confers no permissions.

Version 1 backups are UTF-8 JSON objects containing `body` and a lowercase hex `sha256`. The checksum covers the body serialized with sorted keys, compact separators and unescaped Unicode. The body holds `version`, `owner` and `records`. The reader rejects backups over 32 MiB, invalid revision chains and unsupported versions. It does not merge profiles. The review list is rebuilt on import. The export contains no model weights, embeddings, runtime credentials or token positions.

Facts, preferences and lessons hold text. Sourced knowledge includes a review date. A recorded exchange holds a JSON pair of user and assistant text. Skills hold a procedure, lifecycle state and examples with their test outcomes. Goals hold ordered steps and progress, optional timing and dependencies, a skill revision and literal input when delegated, and the result when complete. Dependencies refer to a stable goal topic across revisions. The current session, pending drafts, grants and initiative settings are transient.

Peer identity, contacts and human chat history live in a separate database; see [Security: Peer networking](SECURITY.md#peer-networking).

## Development and testing

On macOS or Linux, `python3 -B -m unittest discover -s tests` works without a model or internet access. Tests that require unavailable UI, document, Pyflakes or peer packages skip with a reason. Some tests use local sockets. For a full regression run, install the local test packages and the pinned Iroh wheel in a development environment. The suite then uses the local Pyflakes and document wheels. `tests/test_documents.py` exercises all four operations on each format in temporary workspaces and checks reopened files, unchanged package parts, authorization, cancellation and stale edits.

```sh
python3 -B -c 'from raven.setup.dependencies import _install_dependencies; _install_dependencies()'
python3 -m pip install --only-binary=:all: --require-hashes -r raven/peers/requirements.txt
python3 -B -m unittest discover -s tests -v
```

The [CI workflow](../.github/workflows/regression.yml) specifies these steps on Ubuntu with Python 3.12, standard-library-only suites on Ubuntu and macOS, and a portable Windows subset on Python 3.12 and 3.15. See [CONTRIBUTING.md](../CONTRIBUTING.md) for the PowerShell commands. The [live terminal gates](BENCHMARKS.md#release-acceptance) and [preservation comparison](../benchmarks/README.md) require a real model and run separately.
