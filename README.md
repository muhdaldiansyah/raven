# Raven

**A local-first AI agent for your terminal.** Ask questions about your files, inspect the rows behind a calculation and review proposed edits before Raven applies them.

Your model runs on your computer. After setup, chat works offline without a cloud account, subscription or API key.

**Supervised alpha** · Python 3.12+ · Git

[Quick start](#quick-start) · [Try the demo](#your-first-task) · [Features](#what-raven-does) · [Models](#models-and-requirements) · [Permissions](#permissions-and-privacy) · [Docs](#documentation)

<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/readme/sales-mobile.svg">
  <img src="docs/assets/readme/sales.svg" alt="Raven groups all three rows of sales.csv by region. The transcript shows the SQL query and totals of 3.7 grams for Home and 0.3 grams for Lab.">
</picture>

*Typeset excerpt from a [recorded terminal session](benchmarks/results/2026-12-17-alpha1-m2/acceptance.json). The model proposed the query. Raven checked it and computed the sums.*

## Quick start

Install **Python 3.12 or later** and **Git**. On Windows, use `python` in place of `python3`.

```sh
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 run.py
```

Raven opens without a model on a fresh install. Enter **`/model`** and choose one path.

- **Recommended** — Install Qwen3.5-4B Q4_K_M (about 3 GB) and a local runtime. Review the downloads before accepting. Raven verifies model and runtime downloads by size and SHA-256.
- **Installed** — Put a trusted chat GGUF in `models/` and select it by name from this menu. Keep all shards together. You’ll also need a compatible local runtime.

Check `/status` for preparation progress, the active model and available tools. Try asking `What is 7 times 8?`, then `What is half of that?` to continue the conversation. Use `/exit` to quit. Start again with `python3 run.py` from the Raven directory.

The built-in Plain terminal uses the Python standard library. For the full-screen interface, document packages and code checks, run `python3 run.py --setup` and review the [optional downloads](docs/USAGE.md#what-setup-installs).

## Your first task

Try the demo with the recommended model and the included [sales.csv](examples/sales.csv). Start Raven from the repository root.

1. Enter `/workspace examples` to let Raven read the example folder without asking again.
2. Ask `Total grams by region in sales.csv.` Look for a query that groups by `region` and sums `grams` across **all three rows**.
3. After the answer, enter `/workspace off` to revoke the read grant. The conversation stays intact.

Compare the answer with these totals.

| Region | Total |
| --- | ---: |
| Home | 3.7 g |
| Lab | 0.3 g |

Raven uses decimal arithmetic, so the two Lab entries add up to exactly 0.3 g. **Check the inputs as well as the answer.** A model can choose the wrong rows or columns even when the arithmetic is correct.

## What Raven does

- **Continue a conversation.** Stream replies, interrupt generation and ask follow-ups. Raven fits each request to the model’s context window and can summarize older turns.
- **Inspect and edit files.** Search a project, review a proposed change and decide whether to apply it. Raven checks file freshness and [reports which checks ran](docs/USAGE.md#checking-changes).
- **Analyze data.** [Filter CSV rows, group values and calculate totals](docs/USAGE.md#data-analysis-and-piped-modes). Save eligible verified steps in RAM with `/recipe save NAME` and rerun them without a model call. Tool support depends on the model.

**Optional tools** include [Office and PDF support](docs/USAGE.md#documents), [memory and history](docs/USAGE.md#memory-and-history), [voice on Apple Silicon](docs/USAGE.md#voice) and [approved web lookups](docs/USAGE.md#web-lookups).

Explore [skills](docs/USAGE.md#teaching-raven) and [reminders](docs/USAGE.md#plans-tasks-and-reminders) in the user guide. Experimental [peer messaging](docs/NETWORKING.md) starts offline.

## Commands

| In Raven | What it does |
| --- | --- |
| `/help` | Show commands and keyboard shortcuts |
| `/model` | Install or select a model and choose its mode |
| `/runtime` | Choose a supported runtime for Qwen3.5-4B |
| `/status` | Check the runtime, context usage, tools and session statistics |
| `/workspace` | Show the current scope and tools |
| `/clear` | Clear the screen and keep the conversation |
| `/reset` | Start a new conversation |
| `/exit` | Close Raven |

For one reply from your shell, run `python3 run.py "What is 7 times 8?"`. Use `python3 run.py --help` for launch options or see the [command reference](docs/USAGE.md#command-reference) for piped input, workspace startup and messaging.

## Models and requirements

Raven uses Python to manage conversations, permissions and tools. A separate inference runtime runs the model locally. A model may support chat without supporting file or data tools.

| Model | Files on disk |
| --- | --- |
| **Recommended** · Qwen3.5-4B Q4_K_M | About 3 GB |
| **Optional M2 profile** · Qwen4-35B-A3B Ora 2.6 bpw | About 23.4 GB across two shards |

These sizes exclude the runtime and do not predict RAM use. The recommended model runs with llama.cpp. On Apple Silicon with macOS 14 or later, you can also use [Kapitsa](docs/USAGE.md#kapitsa). See [models and modes](docs/USAGE.md#models-and-modes) for runtime selection and fallback behavior.

### Qwen4 Ora on M2

The [Ora profile](docs/USAGE.md#qwen4-ora-on-m2) was tested on a MacBook Air M2 with 16 GB of unified memory. Supply both shards in `models/`. In `/model`, choose **Installed**, select the first shard and confirm **Reasoning** for low-effort chat.

The 20/20 profile requires a [locally built startup filter](docs/ARCHITECTURE.md#ora-startup-filter). Check `/status` for llama.cpp `b13368`, **20 CPU / 20 Metal** expert layers, filtered prefetch and a **4,096-token** context. Without the filter, Raven uses the 8,192-token CPU profile. Raven rejects a filter with a mismatched digest.

Raven verifies both shards before loading this profile and prepares shared conversation history while you type. The first reply can take longer than a follow-up.

## Permissions and privacy

### What a workspace grant means

- **Reads.** By default each file operation requires approval. Relative paths start in the launch directory. `/workspace DIR` changes the working directory and grants ongoing permission to list, search and read inside it. Access elsewhere requires separate approval.
- **Changes.** Writes, deletions and shell commands still require approval. A workspace grant does not confine shell commands to that directory. Review each command carefully and use trusted projects. Commands can read other files as your user. macOS applies [additional restrictions](docs/SECURITY.md#workspace-authorization) that Linux and Windows lack.
- **Revocation.** `/workspace off` revokes standing reads and returns to the launch directory. Previously read content stays in the conversation. Use `/reset` to clear the conversation.

### What stays local

Memory and history recording are off at the start of each session. If enabled, saved records are plaintext under `.raven/`. Downloads and public web lookups need an internet connection. Peer messaging uses the network when you go online.

Raven runs one inference server at a time on `127.0.0.1`. Other local processes can reach it without authenticating. Use a trusted computer and review the [local trust boundary](docs/SECURITY.md#local-trust-boundary).

## What has been tested

[Release acceptance](docs/BENCHMARKS.md#release-acceptance) covered Qwen3.5-4B on one MacBook Air M2 with 16 GB of memory. Windows and Linux still need equivalent live qualification.

Separate Ora measurements on that Mac recorded about 19.4 seconds for model manager startup, 15–18 tokens/s in short chats and a median of about 1.5 seconds to visible text across two compared follow-ups. These limited observations carry no performance guarantee. Performance tuning is [frozen](docs/ARCHITECTURE.md#performance-decision).

## Documentation

- [User guide](docs/USAGE.md) — Setup, commands and feature limits
- [Architecture](docs/ARCHITECTURE.md) — Conversation context, inference and tool verification
- [Security and privacy](docs/SECURITY.md) — Permissions, local data and network access
- [Benchmarks](docs/BENCHMARKS.md) — Historical results and evaluation methods
- [Local diagnostics](docs/architecture/unified-v1/README.md) — Observe a running session with `python3 run.py monitor` in a second terminal on macOS or Linux

## Contribute

[Report a reproducible bug](https://github.com/muhdaldiansyah/raven/issues/new?template=bug.yml) or [share model compatibility results](https://github.com/muhdaldiansyah/raven/issues/new?template=compatibility.yml). Use synthetic examples and report vulnerabilities [privately](SECURITY.md).

On macOS or Linux, run `python3 -B -m unittest discover -s tests` without loading a model. See [Contributing](CONTRIBUTING.md#development-setup) for optional dependencies and the Windows test subset.

## License

Raven is licensed under [Apache-2.0](LICENSE). Downloaded models, runtimes and packages retain their own licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).

*There is always a better way to understand.*
