# Raven

Raven is a local terminal assistant. Chat with a model, ask questions about files, calculate totals from a CSV or review a proposed edit before it touches your project.

Raven runs inference on your computer. Once the model and runtime are installed, ordinary chat works offline without an account, subscription or API key.

**Supervised alpha.** Check the files, rows and commands Raven selects. A calculation can be exact even when the model picked the wrong inputs.

## Quick start

Use Python 3.12 or later and Git. On Windows, use `python` in place of `python3`.

```sh
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 run.py
```

On a fresh installation, enter `/model` and choose one of these options.

- Choose **Recommended** to install Qwen3.5-4B Q4_K_M (about 3 GB) and the local runtime. Review the downloads before accepting. Raven checks their sizes and SHA-256 digests.
- If you already have a trusted chat GGUF, put it in `models/` and choose **Installed** instead. Keep all shards of a split model together. See [Qwen4 Ora on M2](#qwen4-ora-on-m2) for that profile.

Check `/status` for the active model, preparation progress and available tools. Ask a question in the terminal.

For later sessions, run `python3 run.py` from the Raven directory. The Plain terminal works with the Python standard library. Run `python3 run.py --setup` to review optional downloads for the full-screen interface, document support and code checks.

## Your first task

With a tool-capable model, try the included [sales CSV](examples/sales.csv) from the repository root. Enter these lines one at a time in Raven.

```text
/workspace examples
Total grams by region in sales.csv.
/workspace off
```

The file has three rows. Check that the query includes all three and groups by `region`. The expected totals are **Home 3.7 g** and **Lab 0.3 g**. The model proposes the query and Raven computes the sums with decimal arithmetic.

### What a workspace grant means

- By default, each file operation needs approval. Relative paths start in the directory where you launched Raven.
- `/workspace DIR` changes the working directory and lets Raven list, search and read inside it without asking again. Access outside it requires separate approval.
- Writes, deletions and shell commands still require approval. A read grant does not confine a shell command to that folder. Review commands and use trusted projects. [Platform restrictions](docs/SECURITY.md#workspace-authorization) vary.
- `/workspace off` revokes standing reads and returns to the launch directory. Previously read content remains in the conversation. Use `/reset` to start a new conversation.

## What Raven does

| Task | Where to start |
| --- | --- |
| Chat across turns | Stream replies, interrupt generation and check remaining context with `/status`. Raven can summarize older turns as the conversation grows. |
| Work on a project | [Inspect files and review edits](docs/USAGE.md#workspace-and-files). Raven checks file freshness and reports which checks ran. |
| Analyze data | [Calculate, filter and group CSV data](docs/USAGE.md#data-analysis-and-piped-modes). Use `/recipe save NAME` to keep eligible verified steps in memory and rerun them without inference. |
| Work with documents | [Read and edit supported Office files](docs/USAGE.md#documents) or append pages to PDFs after installing the optional packages. |
| Keep information across sessions | [Memory and history](docs/USAGE.md#memory-and-history) start off each session. Saved records are plaintext under `.raven/`. |
| Look up public information | [Review a web lookup](docs/USAGE.md#web-lookups) before sending it. Web requests need a connection. |

Optional features include [voice on Apple Silicon](docs/USAGE.md#voice), [skills](docs/USAGE.md#teaching-raven) and [reminders](docs/USAGE.md#plans-tasks-and-reminders). Experimental [peer messaging](docs/NETWORKING.md) starts offline.

## Commands

| In Raven | What it does |
| --- | --- |
| `/help` | Show available commands and keyboard shortcuts |
| `/model` | Install or select a model and choose its mode |
| `/runtime` | Choose a supported runtime for Qwen3.5-4B |
| `/status` | Inspect the model, runtime, context usage, tools and session statistics |
| `/workspace` | Show the current scope and tools |
| `/clear` | Clear the screen and keep the conversation |
| `/reset` | Start a new conversation |
| `/exit` | Close Raven |

From your shell, use `python3 run.py "What is 7 times 8?"` for one reply or `python3 run.py --help` for launch options. The [command reference](docs/USAGE.md#command-reference) covers workspace startup, piped input, messaging and other controls.

## Models and requirements

Raven uses Python for conversation management, permissions and tools. It runs one local inference server at a time on `127.0.0.1`. Use a trusted computer because other local processes can reach that server. See the [local trust boundary](docs/SECURITY.md#local-trust-boundary).

The recommended Qwen3.5-4B model can use llama.cpp or, on Apple Silicon with macOS 14 or later, optional [Kapitsa](docs/USAGE.md#kapitsa). Available modes depend on the runtime. Other GGUF models may support chat without supporting tools. See [models and modes](docs/USAGE.md#models-and-modes) for selection and fallback behavior.

### Qwen4 Ora on M2

The optional [Ora profile](docs/USAGE.md#qwen4-ora-on-m2) uses Qwen4-35B-A3B Ora 2.6 bpw. Supply both shards (about 23.4 GB total) in `models/`. In `/model`, choose **Installed**, select the first shard and confirm **Reasoning** for low-effort chat.

On a 16 GB M2 with the [local startup filter](docs/ARCHITECTURE.md#ora-startup-filter), check `/status` for llama.cpp `b13368`, **20 CPU / 20 Metal**, filtered prefetch and a **4,096-token** context. Without the filter, Raven uses the 8,192-token CPU profile. Raven verifies both shards before loading the model and prepares shared history while you type. The first reply can take longer than a follow-up.

## What has been tested

[Release acceptance](docs/BENCHMARKS.md#release-acceptance) covered Qwen3.5-4B on one MacBook Air M2 with 16 GB of memory. Windows and Linux still need equivalent live qualification.

Separate, limited Ora measurements on that Mac recorded about 19.4 seconds for model manager startup, 15–18 tokens/s in short chats and a median of about 1.5 seconds to visible text in two compared follow-ups. Performance tuning is frozen. The [engineering decision](docs/ARCHITECTURE.md#performance-decision) records the exact setup, limitations and research references.

## Documentation

- [User guide](docs/USAGE.md) covers installation, commands and feature limits.
- [Architecture](docs/ARCHITECTURE.md) explains how Raven fits context, runs the model and verifies operations.
- [Security and privacy](docs/SECURITY.md) describes permissions, local storage and network access.
- [Benchmarks](docs/BENCHMARKS.md) records historical results and evaluation methods.
- [Local diagnostics](docs/architecture/unified-v1/README.md) explains how to observe a running session with `python3 run.py monitor` from a second terminal on macOS or Linux.

## Contribute

[Report a reproducible bug](https://github.com/muhdaldiansyah/raven/issues/new?template=bug.yml) or [share model compatibility results](https://github.com/muhdaldiansyah/raven/issues/new?template=compatibility.yml). Use synthetic examples and report vulnerabilities [privately](SECURITY.md).

On macOS or Linux, run `python3 -B -m unittest discover -s tests` without loading a model. See [Contributing](CONTRIBUTING.md#development-setup) for optional dependencies and the Windows test subset.

## License

Raven is licensed under [Apache-2.0](LICENSE). Downloaded models, runtimes and packages retain their own licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).
