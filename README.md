# Raven

**A local terminal assistant for asking questions about files, checking calculations and making changes you approve.**

Ask a question, calculate a total or give Raven a file path in the same conversation. Review each file operation and command before it runs.

Raven runs the model on your computer. No account or API key is required. The first download needs a connection unless you provision the assets yourself. Ordinary chat works offline after setup.

*There is always a better way to understand.*

**Supervised alpha.** Live acceptance tests covered Qwen3.5-4B on one MacBook Air M2 (16 GB). We also measured chat performance with [Qwen4 Ora](#qwen4-ora-on-m2) on that Mac. Licensed under [Apache-2.0](LICENSE).

```text
❯ Total grams by region in sales.csv.
  ✓ query_csv  sales.csv data(region TEXT, grams NUMBER), 3 rows
  ✓ query_csv  sales.csv · SELECT region, SUM(grams) FROM data GROUP BY region
               ORDER BY SUM(grams) DESC · 3/3 rows before grouping
               E1 = 3.7  E2 = 0.3
◆ Total grams by region in sales.csv:
- Home: 3.7 grams
- Lab: 0.3 grams
```

In this [recorded session](benchmarks/results/2026-12-17-alpha1-m2/acceptance.json), shown here in the current display, the model proposed a query. Raven checked it and Python computed the sums. The query and matched row count let you see which data went into the answer.

## Quick start

```bash
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 run.py
```

- **Python 3.12 or later** and Git are all you need to start. On Windows, use `python run.py`.
- A fresh installation opens offline without a model. Enter **`/model`** to install one. Raven lists the llama.cpp runtime and the recommended Qwen3.5-4B model (about 3 GB), asks before downloading, and verifies the runtime and model downloads by size and SHA-256. On Apple Silicon with macOS 14 or later it also lists [Kapitsa](docs/USAGE.md#kapitsa), an optional faster runtime for that model (about 4.6 GB to download, 3.1 GB kept). To use your own model, put a trusted chat GGUF file in `models/`.
- The **full-screen terminal UI** and the optional document and code-check packages come from `python3 run.py --setup`. Raven uses the Plain terminal when they are missing. Running `--setup` again offers any optional package that is still missing, for example after an interrupted install. Everything installs inside the Raven folder.

## Optional tools

Open a second terminal in Raven and run `python3 run.py monitor` on macOS or Linux.
The observer needs only Python. It does not start a model. For recorded sessions,
offline evaluation, independent MLX debugging and experimental tuning, see the
[Unified Architecture V1 guide](docs/architecture/unified-v1/README.md).
Use `python3 run.py -- monitor` to send a reserved command name as a prompt.

## Your first task

The example above uses the included [`examples/sales.csv`](examples/sales.csv).

```text
region,grams
Lab,0.1
Lab,0.2
Home,3.7
```

With the recommended model, ask Raven from this directory.

```text
Total grams by region in examples/sales.csv.
```

Raven uses decimal arithmetic, so `0.1 + 0.2` is exactly `0.3`. Check the columns and matched row count before relying on a result. For a sales table with quantity and price, you can also ask for totals by region using `SUM(quantity * price)`.

### What a workspace grant means

- **Reads stay authorized.** After `/workspace DIR`, Raven may list, search and read files in that folder without asking. Other paths still require approval.
- **Writes, deletions and commands ask each time.** Raven shows a preview or command and waits for `y`. Approved commands run with your user's permissions, so approve only commands you trust.
- **Revoke access with `/workspace off`.** This keeps the conversation, including previously read content. Use `/reset` to clear it.
- **Check `/status` for available tools.** Compatible models can use the calculator without a workspace grant.
- **Local data is plaintext.** Memory and history are off until you turn them on, and are stored unencrypted under `.raven/`.

## What Raven does

**Core features** have regression coverage. See [the release gates](docs/BENCHMARKS.md#release-acceptance) for what we checked live.

- **Chat.** Streaming replies in the full-screen UI or the dependency-free Plain terminal, cancellation with Esc or Ctrl+C, `/status` and `/reset`.
- **Long conversations.** Every request is fitted to the model's context window with its own tokenizer. Raven can summarize older turns when needed and recall originals from the session archive.
- **Scoped files and exact edits.** List, search, read, create, edit and delete approved files, with stale-file checks and an approval for each change.
- **Exact computation.** A decimal calculator for the numbers in your message and for Raven's earlier exact results by ID, CSV filters, grouping, aggregates and column arithmetic, and the scripted `--csv`, `--csv-calc` and `--edit` modes.
- **Validation and checks.** Proposals are checked against the tool schema, the workspace boundary and, for reads, your request. Changes get exact-match, freshness and Python syntax checks. Raven reports what changed and what was checked separately from the model's explanation.
- **Model setup and switching.** Install the recommended model on request, add your own GGUF, and switch models, returning to the previous one if the new one fails to start.

**Optional features** stay off until you ask for them.

- **Supervised coding and shell commands.** Inspect, repair and test a project, one approved command at a time. Raven makes no claim of autonomous repository repair.
- **Documents.** Read, create and make exact edits in Word, Excel and PowerPoint files, and append pages to PDFs, after installing the optional packages.
- **Memory and history.** Personal or per-project records you write explicitly, with source dates, corrections and checksummed backups.

**Experimental features** have additional [limits](docs/USAGE.md).

- **Skills, goals and reminders.** Tested one-line text transformations, checklists, and reminders that run while the terminal is open.
- **Web lookups.** `/web` fetches one public excerpt or a PyPI or GitHub release after you approve the request.
- [**DFlash**](docs/USAGE.md#dflash) speculative decoding for the recommended model on Apple Silicon. Choose **Coding** in `/model` and leave the runtime on **Auto** to use Kapitsa DFlash tree when available, then llama.cpp DFlash.
- [**Voice**](docs/USAGE.md#voice). `/voice` lets you speak instead of typing and reads replies aloud in Indonesian on Apple Silicon, `/listen` keeps listening after each reply and `/duplex` lets you talk over the answer, after asking to download its models.
- **Peer networking.** Pairing and messaging between Ravens over Iroh. Development is frozen. [Networking](docs/NETWORKING.md) starts offline.

## How it works

```mermaid
flowchart LR
    U([You]) --> T[Terminal]
    T --> C[Context fitting]
    C --> L[Local model<br/>llama-server on 127.0.0.1]
    L -- reply --> T
    L -- proposal --> V[Validate]
    V --> A{Approve}
    A -- yes --> X[Execute<br/>deterministic code]
    X --> K[Check]
    K -- result --> L
    K -- report --> T
```

The model either answers or proposes an operation. Raven validates the proposal, authorizes it through the standing read grant or your approval, runs it with ordinary code, checks the outcome and returns a bounded result. File contents, web results and peer messages reach the model only as data; they cannot grant permission. Details are in [Architecture](docs/ARCHITECTURE.md).

**Current evidence.** On the reference M2, Qwen3.5-4B passed all eight [terminal gates](docs/BENCHMARKS.md#release-acceptance) and all eight [action cases](docs/BENCHMARKS.md#preservation-comparison). In 24 short conversations, the direct model and Raven Chat passed the same 22. With workspace tools enabled, Raven gained one case and lost one. The comparison covers short, automatically scored tasks.

**Three limitations.**

1. **The model can be wrong.** It can pick the wrong operation, operands or rows, and Raven cannot judge intent. Read the operation line and Raven's report before relying on a result.
2. **One tested computer.** Full live gates cover Qwen3.5-4B on one Apple Silicon Mac. [Three other chat models](docs/BENCHMARKS.md#alternative-chat-models) passed basic chat checks there. Their templates reported no tool-call support. Raven now reads tool calls from the reply text when a template shows tools that llama.cpp cannot parse, so SmolLM3 can use workspace tools ([details](docs/USAGE.md#workspace-and-files)). Windows and Linux still need live qualification.
3. **Your account is trusted.** Approved commands run as you, the local server does not authenticate other local processes, and local data is plaintext. See [Security](docs/SECURITY.md).

## Commands

| Command | What it does |
| --- | --- |
| `/help` | Commands and keyboard shortcuts |
| `/model` | Install or choose a model, runtime and mode (General, Coding, Reasoning or Automatic) |
| `/runtime` | Switch the recommended Qwen3.5-4B between Kapitsa and llama.cpp without changing model or mode |
| `/status` | Model, runtime, mode, checkpoint, decoding and reasoning, context use, limits and active tools |
| `/workspace DIR` | Grant standing reads in `DIR` · `/workspace` alone shows tools and scope |
| `/workspace off` | Revoke standing reads and return to the launch directory |
| `/recipe save NAME` · `/recipe NAME VALUES` | Keep the read-only steps of the last verified answer, then rerun them with new numbers or files without the model |
| `/reset` | Start a new conversation |
| `/voice` · `/listen` · `/duplex` | Turn speaking and spoken replies on or off, keep talking back and forth, or talk over the answer (Apple Silicon) |
| `/memory` | Memory controls; off until `/memory on` or `/memory project` |
| `/web auto QUESTION` | Plan up to three searches, approve once, and check excerpts locally |
| `/web QUESTION` | Approved public lookup |
| `/copy` | Copy the last reply (full UI) |
| `/exit` | Quit |

Command-line options: `--workspace DIR`, `--setup`, `--messaging-only`, `--csv`, `--csv-calc`, `--edit`, `--max-tokens N` (a ceiling for every model step, default 4,096 for Qwen3.5-4B Reasoning and 2,048 otherwise), or a quoted prompt for one reply. The [command reference](docs/USAGE.md#command-reference) lists everything else, including memory, skills, reminders and networking.

## Models and requirements

| In `/model` | Contents |
| --- | --- |
| **Recommended** | Qwen3.5-4B Q4_K_M (about 3 GB), downloaded on request and verified by SHA-256, with a 32,768-token context. This is the model used for release acceptance. |
| **Installed** | Every complete GGUF in `models/`, listed by file name. Most custom models use 8,192 tokens. Without a valid selection Raven prefers the starter, then the first eligible local model. |

Raven runs one inference server at a time on `127.0.0.1`. [llama.cpp](https://github.com/ggml-org/llama.cpp) build `b13041` runs everywhere, plus `b13368` with Metal Flash Attention for the recommended model on Apple Silicon and the optional M2 Ora profile. Where it is installed on Apple Silicon with macOS 14 or later, [Kapitsa](https://github.com/nace-ai/kapitsa) 0.2.45 runs the recommended model instead. Raven falls back to llama.cpp if Kapitsa fails to start, unless you selected Kapitsa or llama.cpp explicitly as the runtime in `/model` ([Usage](docs/USAGE.md#kapitsa)). A GGUF can load without supporting chat or workspace tools. [Report how a model works for you](CONTRIBUTING.md#ways-to-help).

You need about 3 GB of disk for the recommended model and runtime, plus 3.1 GB for Kapitsa. Raven and the server used about 4.3 GiB of memory with it loaded on the reference Mac.

### Qwen4 Ora on M2

If you already have both Qwen4-35B-A3B Ora 2.6 bpw shards (about 23.4 GB total), put them in `models/`. Run `python3 run.py`, open `/model`, choose **Installed**, select the first shard and confirm **Reasoning** for low-effort chat.

The optional [M2 profile](docs/USAGE.md#qwen4-ora-on-m2) requires the local startup filter on a 16 GB M2. Check `/status` for llama.cpp `b13368`, **20 CPU / 20 Metal**, filtered prefetch and a **4,096-token** context. Without the filter, Raven uses the 8,192-token CPU profile.

Raven verifies both shards before loading the model and prepares shared conversation history while you type. On the reference Mac, model manager startup took about 19.4 seconds. Short chats ran at 15–18 tokens/s. In a small follow-up comparison, the median wait for visible text was about 1.5 seconds. The first reply can take longer.

Performance tuning is frozen. The [engineering decision](docs/ARCHITECTURE.md#performance-decision) records the tested configuration, measurement limits and conditions for reopening the work.

## Contribute

Raven needs evidence more than features. You can help without writing code:

- **Report a model.** Tell us which GGUF loads, chats, keeps a second turn and handles a workspace on your computer, and where it fails: [compatibility report](https://github.com/muhdaldiansyah/raven/issues/new?template=compatibility.yml).
- **Share a failing example.** A synthetic input with the result you expected is often worth more than a new feature: [bug report](https://github.com/muhdaldiansyah/raven/issues/new?template=bug.yml).
- **Improve a check.** Validation, verification and benchmark cases are small, testable pieces of code: see [CONTRIBUTING.md](CONTRIBUTING.md).

On macOS or Linux, run `python3 -B -m unittest discover -s tests` without a model or internet access. On Windows, use the [portable subset](CONTRIBUTING.md#development-setup). Report security problems privately as described in [SECURITY.md](SECURITY.md).

## Documentation

| Document | Contents |
| --- | --- |
| [User guide](docs/USAGE.md) | Setup, every command, files, documents, data analysis, memory, skills, web lookups, limits |
| [Architecture](docs/ARCHITECTURE.md) | Module map, turn lifecycle, context, runtimes, verification, data formats |
| [Security](docs/SECURITY.md) | Trust boundary, authorization, local data, downloads, network disclosure |
| [Benchmarks](docs/BENCHMARKS.md) | Release acceptance, the preservation comparison, measurements and how to reproduce them |
| [Networking](docs/NETWORKING.md) | The frozen peer-networking feature |
| [Contributing](CONTRIBUTING.md) | Development setup, reports and pull requests |

## License

Raven is licensed under the [Apache License 2.0](LICENSE). It downloads llama.cpp (MIT), Kapitsa (Apache-2.0) on Apple Silicon, the Qwen3.5-4B model (Apache-2.0) and optional Python packages from pinned upstream sources and does not redistribute them. Each keeps its own license. Sources, attributions and license texts are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Local debugging

Use `/debug status` or `/debug off` for the optional local [Tarsier observer](docs/research/tarsier-observability-v1/README.md). On POSIX the default is metadata in memory. Start with `RAVEN_MONITOR=off python3 run.py` to disable the socket.
