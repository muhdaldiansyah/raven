# Raven

**A local-first AI assistant for the terminal.**

Raven runs an open-weight language model on your own computer and gives it a small set of deterministic tools. The model does what language models do well: it understands your request, chooses an operation and explains the result. The exact work (arithmetic, CSV aggregation, file edits, checks) is done by ordinary code. Raven validates each proposed operation, asks for your approval where it matters, and verifies the outcome before reporting it.

Raven starts offline and needs no account, API key, subscription or cloud service. Your conversations, memory and files stay on your machine. Two Ravens can also pair directly, on the same network or across the internet, without a server of your own.

## Preview

A real session in Raven's Plain terminal, asking about a five-row `sales.csv`:

```text
$ python3 run.py --workspace ~/demo
Raven (Qwen3.5-4B-Q4_K_M.gguf selected)
Workspace: ~/demo
Preparing local AI in the background. Use /status for progress.
Type /help for commands.

❯ In sales.csv, total quantity times price by region. Highest total first.
Loading model…
[query_csv] sales.csv · SELECT region, SUM(quantity * price) FROM data GROUP BY region ORDER BY SUM(quantity * price) DESC · 5/5 rows before grouping
◆ Total quantity × price by region (highest first):

| Region | Total |
|--------|-------|
| South | 51.50 |
| East | 48.75 |
| North | 44.00 |

15.15s total | 12.69s TTFT | 22.4 tok/s | 1934 in | 112 out

❯ Which region led, and by how much over the next one?
◆ The **South** region led with a total of **51.50**.

The next region was **East** with **48.75**.

The difference is: 51.50 - 48.75 = **2.75**

So the South led by **2.75** over the next region.

4.00s total | 0.56s TTFT | 21.9 tok/s | 1842 in | 76 out
```

The `[query_csv]` line is the query the model proposed. Raven validated it and evaluated it in Python over every row, so the totals are computed, not generated. The follow-up was answered from the conversation. The first turn's time includes loading the model, because the question was sent while Raven was still preparing it. The session was captured on a MacBook Air M2 (16 GB) with the Default model on 17 December 2026; it is unedited except for the shortened workspace path. The full terminal UI shows the same conversation with rendered Markdown.

## Why Raven?

- **Your computer, your data.** The model runs on a loopback server on your machine. Nothing you type leaves it unless you choose a network feature, such as messaging a friend or an approved web lookup.
- **Nothing to sign up for.** No account, key or subscription. Models are ordinary GGUF files that you can inspect, replace or delete.
- **Exact answers from your data.** Language models are unreliable at arithmetic and bookkeeping. Raven lets the model interpret and lets code compute, so totals, edits and file operations can be checked.
- **Actions you can see and stop.** Writes, deletions and shell commands wait for your approval. Raven reports what actually happened, separately from the model's explanation.
- **A conversation that lasts.** Every request is fitted to the model's real context window. Older turns are summarized when needed and can be recovered.
- **Memory you curate.** Raven remembers only what you choose to save: facts, preferences, tested skills and reminders, stored locally and kept under your review.
- **Ravens that talk to each other.** Paired devices message over end-to-end encrypted connections. Each Raven can answer a friend's questions without exposing its owner's files or history.

## Capabilities

Status labels: `Stable` means regression-tested and qualified live on the reference Mac for supervised use. `Limited` means it works within a deliberately narrow, documented scope. `Experimental` means available but only partly qualified. Details for every capability are in the [user guide](docs/USAGE.md).

**Conversation and context**

- **Streaming chat** `Stable`: Markdown replies stream into a full-screen terminal UI or a dependency-free Plain fallback, with follow-ups in one continuous conversation.
- **Context management** `Stable`: each request is fitted to the model's context window (32,768 tokens for the Default) using the model's own tokenizer. Older exchanges are summarized when needed while the originals stay archived, and relevant archived text can be recovered.

**Memory, skills and reminders**

- **Memory and history** `Stable`: opt-in personal or per-project records, sourced knowledge with review dates, and optional conversation history, with revisions and checksummed backups. Automatic recall matches words, so it can miss paraphrases.
- **Natural-language requests** `Limited`: with memory open, `Raven, remind me…` becomes a draft you confirm before anything is saved. Drafts can misread a request.
- **Skills** `Limited`: teach a one-line text transformation, test it on examples, promote it, then apply it deterministically.
- **Goals and reminders** `Limited`: checklists, tasks with dependencies and deadlines, and reminders, which run only while the terminal is open.

**Files and documents**

- **Workspace tools** `Stable`: after `/workspace DIR`, Raven can list, search, read, create, edit and delete files inside that folder, and propose shell commands.
- **Documents** `Limited`: read, create and edit Word, Excel, PowerPoint and PDF files without Office. Edits replace exact phrases or cells; PDFs accept appended pages. Checked with simple documents on macOS.

**Exact computation and verification**

- **Data analysis** `Stable`: CSV filters, grouping, aggregates, ordering and column arithmetic, evaluated in Python with decimal arithmetic and reported with the matched row count. Division, nested arithmetic and OR filters are not supported.
- **Arithmetic** `Stable`: addition, subtraction and multiplication of the numbers in your message, computed with a decimal calculator.
- **Action validation and self-correction** `Limited`: before a read, Raven checks the target against your request and rejects explicit prohibitions, clear mismatches and instructions that came from untrusted data. The model can revise a rejected read up to twice. Covers simple English and Indonesian phrasing.
- **Verification** `Stable`: exact-match and freshness checks before a change is written, reopen-and-compare for documents, Python syntax and name checks, and optional project test commands.

**Connectivity and models**

- **Peer-to-peer communication** `Experimental`: pair with a 6-digit code, message friends, ask a friend's Raven with `@raven`, or have your Raven ask theirs with `@ravens`. Each `/online` lets you choose the local network only, or the internet as well.
- **Web lookups** `Experimental`: `/web` finds a short public excerpt with its link, or the latest PyPI or GitHub release. Each request needs approval.
- **Model management** `Stable` for the Default, `Limited` for Advanced and custom models: switch models, with a return to the previous model if a switch fails, and choose a reasoning mode. Optional DFlash speculative decoding on Apple Silicon is `Experimental`.

## Quick Start

You need Python 3.12 or later and Git. Raven runs on macOS, Linux and Windows (x86_64 and arm64), but has been qualified live only on one Apple Silicon Mac (see [Project status](#project-status-and-limitations)).

```bash
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 run.py
```

On Windows, use `python run.py` in PowerShell. Raven opens immediately and offline, with no model, packages or account required.

1. **Get a model.** Enter `/model`. Raven lists what it would download (the llama.cpp runtime and, if needed, the Default model, about 3 GB) and asks before downloading. Every download is checked against a pinned size and SHA-256. To use your own model, put a GGUF file in `models/` instead.
2. **Ask something.** Type a question. Once a model is installed, Raven prepares it in the background at every start.
3. **Work with files.** Enter `/workspace ~/project` to enable file tools for that folder.
4. **Explore.** `/help` lists commands; `/exit` quits.

For the full terminal UI and the optional document and code-check packages, run `python3 run.py --setup` once. Everything installs inside the Raven folder; Raven never installs drivers, system packages or global Python packages. See [Setup and maintenance](docs/USAGE.md#setup-and-maintenance).

## Usage Examples

**Analyze data from a script.** The model only interprets the question; Python computes the answer, so `0.1 + 0.2` is exactly `0.3`:

```console
$ printf 'region,grams\nLab,0.1\nLab,0.2\nHome,3.7\n' | python3 run.py --csv "Total grams by region."
Loading llama-server...
Inferred view: SELECT region, SUM(grams) FROM data GROUP BY region (3/3 rows matched)
[{"region": "Lab", "SUM(grams)": "0.3"}, {"region": "Home", "SUM(grams)": "3.7"}]

$ printf 'This is a smal test.\n' | python3 run.py --edit "Fix the typo."
Loading llama-server...
1 exact replacement(s). Review the result before use.
This is a small test.
```

**Read and edit files.** After `/workspace DIR`, ask in plain language. Raven shows each proposed write or command and waits for `y` or `n`:

> Read brief.txt. Which CSV does it mention?
>
> Update the heading in report.md to name the region with the highest total.

**Create documents.** No Office installation is needed:

> Create stock.xlsx with columns Item and Quantity and two rows, Pen with 12 and Pad with 8.
>
> Read minutes.docx and replace “Due Friday” with “Due Monday”.

**Remember things and set reminders.** Memory is off until you open it, and every natural-language request becomes a draft you confirm:

```text
open my memory
Raven, please store the fact that Linden gate is South
confirm draft
Raven, in 12 minutes please remind me to collect the keys
confirm draft
Raven, turn on reminders for me
confirm draft
```

**Teach a skill.** Test it on two examples before promoting it. Each command returns the record number to use next:

```text
/teach ticket code = take text before / then uppercase then prefix REF-
/test 1 ab/17 => REF-AB
/test 2 df/42 => REF-DF
/promote 3
/apply 4 wx/92
```

**Talk to another Raven.** On both computers enter `/online` and choose the local network. Select the other device, check that both screens show the same 6-digit code, and answer `y`. Then type a message to your friend, or start a line with `@raven` to ask their Raven. For friends on other networks, use `/invite` and `/add`; see [Networking](docs/NETWORKING.md).

## Commands

| Command | What it does |
| --- | --- |
| `/help` | Commands and keyboard shortcuts |
| `/model` | Choose a model and reasoning mode; install the runtime or Default |
| `/status` | Active model, context use, limits and preparation progress |
| `/workspace DIR` | Enable file tools in `DIR` (`/workspace` alone shows the scope) |
| `/chat` | Turn workspace tools off and keep the conversation |
| `/web QUESTION` | Approved public lookup; also `/web pypi:PACKAGE` and `/web github:OWNER/REPO` |
| `/memory on` | Open personal memory (`/memory project` for this folder, `/memory off` to close) |
| `/remember TOPIC = DETAIL` | Save a fact; `/recall WORDS` searches saved records |
| `/history on` | Keep completed exchanges in the open memory scope |
| `/plan GOAL` | Draft a checklist; `/tasks` shows goals and reminder settings |
| `/online` | Go online on your LAN or the internet and select friends |
| `/friends` | Manage friends, requests and remote AI permissions |
| `/offline` | Turn peer networking off |
| `/copy` | Copy the last response (full terminal UI) |
| `/reset` | Start a new conversation (`/clear` only clears the screen) |
| `/exit` | Quit |

Command-line options: `--workspace DIR`, `--setup`, `--messaging-only`, `--csv`, `--csv-calc`, `--edit`, `--max-tokens N`, or a quoted prompt for a single reply. The [command reference](docs/USAGE.md#command-reference) lists every command, alias and keyboard shortcut.

## Models and System Requirements

| Choice in `/model` | Model | Notes |
| --- | --- | --- |
| **Default** | Qwen3.5-4B Q4_K_M (about 3 GB) | Downloaded on request and verified by SHA-256. 32,768-token context. |
| **Advanced** | Qwen4-35B-A3B Ora 2.6bpw | Never downloaded automatically; supply the files and select it explicitly. CPU decoding with memory-mapped weights; 8,192-token context. |
| **Custom** | Any compatible GGUF in `models/` | Basic file and header checks only. 8,192-token context. Split models are selected by their first shard. |

Raven runs one [llama.cpp](https://github.com/ggml-org/llama.cpp) server at a time on `127.0.0.1`: build `b13041` on every platform, plus the optimized `b13368` with Metal Flash Attention for the Default on Apple Silicon. Reasoning can be Off, Auto or On where the model supports it. On Apple Silicon, the Default can also use an optional DFlash draft model for speculative decoding.

Requirements:

- **Python:** 3.12 or later. Raven itself needs no third-party Python packages; the full terminal UI, document support, code checks and networking are optional installs.
- **Disk:** about 3 GB for the Default model plus a small runtime.
- **Memory:** Raven and the server used about 4.3 GiB with the Default loaded on the reference Mac.
- **Tested hardware:** MacBook Air M2 with 16 GB. macOS on Intel, Linux and Windows have offline and mocked test coverage only.

Runtime selection and context handling are explained in [Architecture](docs/ARCHITECTURE.md).

## Architecture

```mermaid
flowchart LR
    U([You]) --> T[Terminal]
    T --> C[Conversation context]
    M[(Opt-in memory)] -. records .-> C
    C --> L[Local model<br/>llama-server on 127.0.0.1]
    L -- reply --> T
    L -- tool proposal --> V[Validate]
    V --> A{Authorize}
    A -- approved --> X[Execute<br/>deterministic code]
    X --> K[Verify]
    K -- observation --> L
    K -- operation report --> T
    P[Paired Ravens] <--> T
```

A turn starts in the **terminal** and passes through **context management**, which fits recent exchanges, any summary and memory records you opened into the model's window. The **local model** either replies or proposes a tool call. Raven **validates** the proposal against its schema, the workspace boundary and, for reads, your request. It **authorizes** the call through a standing read grant or your explicit approval, then **executes** it with deterministic code. Finally it **verifies** the outcome and returns a bounded observation so the model can continue. Memory, web results and peer messages reach the model only as data: they cannot authorize an action, and generated text is never run as a command. Remote requests from paired Ravens get a separate, stateless, tool-free completion.

The module map, the turn lifecycle, data formats and runtime details are in [Architecture](docs/ARCHITECTURE.md).

## Performance

These are recorded measurements from a MacBook Air M2 with 16 GiB. Conditions differ between the two tables, so compare rows only within a table.

**Local AI**, with the Default model, 32,768-token context, reasoning off and llama.cpp `b13171`:

| Measurement | Result |
| --- | ---: |
| Launch to interactive prompt | 0.20–0.22 s |
| Background model preparation | 2.25–2.43 s |
| Time to first token, first prompt after preparation | 0.19 s |
| Time to first token, follow-up | 0.27 s |
| Decode speed | 23.9–24.1 tok/s |
| Memory before loading / with model loaded | 42.8 MiB / 4.24–4.29 GiB |

The current optimized runtime, `b13368`, matched `b13171` replies and decode speed in a smoke check, but this table has not been repeated on it.

**Peer networking**, with two Raven processes on the same Mac over its LAN interface (16 December 2026):

| Measurement | Result |
| --- | ---: |
| Nearby device discovery | 10.4 ms median |
| Reconnection after restart, new port and stale address | 1.38 s median, no re-pairing |
| Discovery traffic sent, two peers online | 221.6 B/s |
| Idle memory, offline / online | 43.1 MiB / 52.3 MiB |

Full tables, methods, earlier baselines and reproduction steps are in [Benchmarks](docs/BENCHMARKS.md).

## Privacy and Security

- **Offline by default.** The model server listens only on `127.0.0.1` with its web UI disabled. Ordinary chat never goes online.
- **Your data stays local, and it is plaintext.** Conversations stay in memory unless you turn on history. Memory, history and peer contacts are stored unencrypted under `.raven/`, so keep the Raven folder private and keep secrets out of prompts and records.
- **Nothing happens to your files by default.** A new conversation has no file access. Workspace tools need `/workspace DIR`. Writes, deletions, shell commands and project checks each need your approval. Approved commands run with your user's permissions, so approve only commands you trust.
- **Networking is optional.** It is off at every start. Local-network mode uses no internet services. Internet mode uses n0's free public Iroh relays, which have rate limits and no service guarantee, and lets their operators see your IP address, Raven ID and connection timing, but never message contents. An idle Raven in internet mode measured about 12 MB per hour of network probes.
- **Remote AI is isolated.** A friend's Raven can ask yours a question only after you allow it, per friend and per session. It gets a single stateless, tool-free answer of at most 256 tokens and never sees your history, memory or files.
- **Web lookups disclose the request.** Each `/web` request needs approval. Questions go to Parallel's anonymous search service and release lookups to PyPI or GitHub; the destination sees your IP address and the request.
- **Verified downloads.** Runtime and model downloads are checked against pinned sizes and SHA-256 values.

Threat details, storage locations, the pairing protocol and what each grant covers are in [Security](docs/SECURITY.md).

## Project Status and Limitations

Raven Core V1 is ready for **supervised local use**. Full Core V1 qualification remains open.

- **Tested environment.** Live qualification covers one MacBook Air M2 with 16 GB and the Default model. macOS on Intel, Linux and Windows have offline and mocked coverage only.
- **Peer networking is experimental.** It is qualified with two processes on a single Mac. Mac-to-Windows tests on a real network, local or internet, have not been run, and internet connectivity holds a partial pass. Both devices need the same Raven revision.
- **The model can be wrong.** It can choose the wrong tool or calculation, omit conditions, repeat approval requests, or claim work is complete without evidence. Review each proposal and Raven's operation and verification report before relying on a result.
- **A small local model has limits.** Its knowledge can be stale, summaries can omit details, and long conversations or compaction add latency. Cancelling can wait for the current prompt-processing batch to finish.
- **Custom models are your responsibility.** They depend on llama.cpp and template compatibility and on available memory. Reasoning mode and model size give no assurance of answer quality.
- **Scoped features.** Document editing, skills, reminders and `/web` work within the limits described in the [user guide](docs/USAGE.md).

## Documentation

| Document | Contents |
| --- | --- |
| [User guide](docs/USAGE.md) | Setup and maintenance, full command reference, files, documents, data analysis, memory, skills, reminders, web lookups, limits |
| [Networking](docs/NETWORKING.md) | Connection modes, pairing, friends on other networks, costs, retired distributed computing |
| [Security](docs/SECURITY.md) | Defaults, workspace authorization, local data, downloads, web disclosure, pairing and remote AI protocols |
| [Architecture](docs/ARCHITECTURE.md) | Module map, turn lifecycle, context management, runtime selection, verification config, data formats, testing |
| [Benchmarks](docs/BENCHMARKS.md) | Qualification status, measurements, regression history, research records, reproduction |

## Licenses

Raven downloads third-party components from pinned upstream sources and does not redistribute them. Each keeps its own license:

| Component | License |
| --- | --- |
| llama.cpp (inference runtime) | MIT |
| Qwen3.5-4B (Default model) and Qwen3.5-4B DFlash draft | Apache-2.0 |
| Iroh 1.2.0 (optional networking) | MIT or Apache-2.0 |
| prompt_toolkit, Pyflakes and the document libraries (optional) | BSD-2-Clause, BSD-3-Clause, MIT, MIT-CMU and PSF-2.0 |

Pinned sources, attributions and full license texts are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
