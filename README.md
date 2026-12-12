# Raven

*There is always a better way to understand.*

Raven is a minimal, local-first terminal interface for running and interacting with language models. It runs a local GGUF language model through a managed `llama-server` (`llama.cpp` `b13041`) process using the Python standard library, and `prompt_toolkit` for its inline scrollback terminal interface. The Default model is `Qwen3.5-4B-Q4_K_M.gguf`, which the installer downloads. The optional Advanced model, Qwen4-35B-A3B (Ora 2.6bpw, two GGUF shards), is never downloaded by Raven and is used only when you select it.

V1 is intentionally limited to offline chat, reasoning, model management, and RAM-only conversation context. Web retrieval, agent tools, RAG and persistent memory are outside this release scope.

## Prerequisites

- Python 3.12 or later with pip available. No virtual environment or manual package installation is required; the installer places pinned `prompt_toolkit` (`3.0.52`) inside `.raven/` without modifying global Python packages.

## Quick Start

From the repository root:

```sh
# macOS / Linux
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 install.py
python3 run.py
```

```powershell
# Windows
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python install.py
python run.py
```

`install.py` detects your OS and CPU architecture, downloads the pinned `llama.cpp` release (`b13041`) into `bin/llama/` and `Qwen3.5-4B-Q4_K_M.gguf` from [ggml-org/Qwen3.5-4B-GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) into `models/` over HTTPS-only connections (including redirects), verifies expected sizes and SHA-256 checksums, safely extracts the runtime archive, and installs the workspace-local TUI packages into `.raven/`.

Hardware-aware recommendations (WhichLLM 0.6.10, isolated workspace environment) are paused while the selector offers only Default, Advanced and Custom; `python3 install.py --advisor` still prepares them. Discovery runs only during installation, not normal startup. It does not download recommended model weights or switch models. If the optional dependency or discovery fails, Default, Advanced and Custom are unaffected. Recommendation cache entries expire after seven days; rerun the installer to refresh expired entries. The advisor's source-only dependency dbgpu is pinned to 2025.12 and built inside the optional environment. Estimates are not measured Raven performance. Raven records bounded local decode observations from successful interactive turns, without storing prompts or replies. After at least three qualifying observations, /status and the local selector show median observed tok/s separately; ranking remains estimate-based. The selector browses cached recommendations offline. A separate explicit confirmation is required for network access and model acquisition.

Installer options:

- `python3 install.py --dry-run` — print resolved downloads, checksums, and local package targets without writing files.
- `python3 install.py --force` — re-download and reinstall the pinned runtime, default model (preserves any custom GGUF file).
- `python3 install.py --advisor` — also run optional WhichLLM setup and discovery (off by default; `--skip-advisor` is accepted and has no effect).
- `python3 install.py --run` — install and launch Raven immediately.

## Usage

```sh
python3 run.py
python3 run.py "Explain TCP/IP."
python3 run.py --max-tokens 1024 "Explain how a TCP handshake works."
```

- **Terminal interface:** Inline, scrollback-native terminal UI (no alternate screen, so native mouse scroll, text selection, and terminal history keep working) with a model-independent welcome banner, a live model status bar, streaming Markdown formatting (headings, emphasis, inline code, fenced code blocks, lists, blockquotes, tables, and citations), live generation activity with spinner and elapsed time, auto-growing multiline composer, interactive `/` command menu, session-only prompt history (`Up`/`Down`), and performance telemetry. `Enter` sends, `Ctrl+J` / `Alt+Enter` / trailing `\` + `Enter` adds a newline, `Esc` or `Ctrl+C` cancels an active turn, `Ctrl+C` clears a non-empty draft (or exits when empty), and `Ctrl+L` clears the screen. `NO_COLOR` and ASCII-only terminals are supported. Non-TTY and single-prompt usage retain plain output. Interactive conversation context is RAM-only, independent of visible terminal scrollback and prompt recall. Single-prompt usage remains stateless.
- **Local chat:** Each user turn uses one local completion, with no model tool execution. Raven can answer from model knowledge and user-provided context; it cannot retrieve or verify live external information.
- **Privacy notice:** Model inference and context fitting use only the local loopback server (`127.0.0.1`, `--offline`, `--no-webui`). Ordinary chat needs no internet connection after installation. Installation and explicitly confirmed model acquisition may use the network; chat content is not sent to external providers.
- **Automatic lifecycle:** Raven manages at most one loopback-only `llama-server` process per workspace, starts it automatically, and cleans up `llama-server` on exit, EOF, Ctrl-C, timeout, `SIGTERM`, or `SIGHUP`.
- **Interactive commands:** Type `/` to open the command menu: `/help` lists commands and shortcuts, `/clear` clears the screen without resetting context, `/reset` starts a fresh conversation, `/copy` copies the last response to the clipboard, `/model` opens the model and reasoning selector, `/status` shows session stats, and `/quit` or `/exit` exits. `Esc` or `Ctrl+C` cancels the active phase (model generation or model loading) and returns to the prompt.
- **Output & limits:** All model text is sanitized before display (control characters escaped, newlines and tabs preserved); interactive TUI turns render formatted Markdown, while single-prompt and piped runs emit plain sanitized text. Output defaults to 2,048 tokens (`--max-tokens` accepts `1`–`4096`), prompts are bounded to 16 KiB, and turns have a 180-second wall-clock timeout (600 seconds for the slower Advanced Qwen4 runtime). The output cap never exceeds half of the active context window. Truncated responses exit with code `1`; cancelled runs exit with code `130`.

## Model Management

Download GGUF models yourself and place regular, complete model files directly in `models/`. Raven discovers them dynamically, without downloading or deleting weights. The installer preserves extra GGUF files. A split model named `NAME-00001-of-0000N.gguf` … `NAME-0000N-of-0000N.gguf` is one logical model: it is listed and selected by its first shard, every shard is header-checked, and it is loadable only when all shards are present. A secondary shard is never loadable on its own; an incomplete set is reported. If there is no valid saved selection, Default (Qwen3.5-4B) is used when it is complete, otherwise the first other discovered model in deterministic order. Advanced is never chosen automatically, even when its files are present; an existing saved selection (including Qwen4) is kept. `.raven/config.json` stores the model filename and reasoning mode, so no migration was needed.

Run `python3 run.py`, type `/model`, then:

- Up/Down selects **Default** (Qwen3.5-4B Q4_K_M, everyday intelligence), **Advanced** (Qwen4-35B-A3B Ora 2.6bpw, more demanding tasks, low-memory runtime) or **Custom** (your own GGUF models: every complete installed model; incomplete split models are listed as not loadable). Enter opens the category. An empty category explains whether the model is missing or incomplete. Advanced is larger but not claimed to be more accurate than Default; it is subject to model capability and available memory.
- Up/Down selects an installed model, with the current model marked and the total size of all its shards shown.
- Left/Right selects Off, Auto, or On reasoning. Off is the default for a newly selected model; Auto delegates to llama.cpp's chat template, and On requests thinking. These are runtime modes, not guarantees of intelligence, token budgets, or reasoning support.
- Enter applies and saves a local choice; Esc returns to categories or cancels without changing the active model. `/status` displays session statistics.

Each model starts with a deterministic runtime profile chosen from its GGUF architecture and, for Ora, the exact artifact filename (no probing). The measured Ora 2.6bpw profile uses Metal for the backbone and keeps per-layer embeddings on CPU, reserving about 11 GiB while loaded on the tested Apple M2 with 16 GB RAM. Other `qwen4exp` artifacts use the mmap/CPU profile. Both refuse to start while macOS reports elevated memory pressure. Other models, including Default, use the generic llama.cpp settings. If Advanced or Custom cannot start, interactive Raven explains why and asks before starting Default for that session; it never falls back silently, never falls back from Default itself, and does not change the saved selection. If Default is missing or damaged, run the installer (`--force` to re-download).

Raven retains the workspace lock, stops the old server before starting the new one, verifies readiness and server identity, then atomically saves `.raven/config.json`. A failed or cancelled switch attempts to restore the prior model; if restoration fails Raven exits rather than using a broken runtime. The welcome banner shows static application information only; the bottom status bar shows the candidate while loading and the active model after success or rollback. Existing visible scrollback and TUI prompt history remain unchanged. Completed conversation turns stay in RAM when changing models or reasoning mode. The new model renders and tokenizes the context independently.

Raven checks explicit `chat_template_caps` metadata from the active local server's `/props` endpoint. If the runtime explicitly reports no thinking support, On is unavailable for the active model and a requested On switch to such a model is rejected. Missing metadata is labeled unverified, not inferred from a filename. Unknown capability and successful loading do not establish reliable thinking. Custom models must be compatible with the installed llama.cpp build and its templates.

> **Custom GGUF trust boundary:** For the pinned default model, `install.py` verifies both expected byte size and SHA-256. Other local GGUFs receive basic header, readability and workspace containment checks; this does not establish provenance, full integrity, or compatibility with every chat template. Recommended downloads are restricted to public ungated single-file GGUF artifacts, resolved to a commit SHA with exact size and LFS SHA-256 metadata. The file is staged privately, checked for integrity, known architecture and context, and published without overwriting existing files. Current hardware is rechecked before activation; failed activation uses existing rollback. This is not a guarantee of model quality or safety. Split GGUF sets are used in place; they are never merged or rewritten.


## Conversation Context V1

Interactive Raven retains up to 64 complete user/assistant exchanges and 256 KiB of serialized dialogue in RAM. Before each generation, it uses the active local server's `/apply-template` and `/tokenize` endpoints to fit whole exchanges into the context window the server reports in `/props` (8,192 tokens for the current profiles), reserving the requested output cap plus a 256-token margin.

The history sent to the model starts at a fixed exchange, so the server can reuse its cached prompt prefix. When the history no longer fits, or the store drops an exchange that is still being sent, the start moves forward once, in a single jump. The new start is the most recent block of exchanges that fits in 512 history tokens and 16 exchanges, and the block is never larger than half of the store or the context. Exchanges left out this way are never sent again.

Measured on an Apple M2 with Qwen3.5-4B-Q4_K_M over 170 turns:
- **Before** (`c9e19b0`): once the store filled, every request re-processed the retained history. That meant 103 near-full re-prefills and a time to first token of 7.8 to 17.4 s on every turn.
- **After** (`cec2b53`): zero near-full re-prefills and 96.6 % prompt-cache reuse. Three isolated rollover turns re-process about 500 tokens each, taking 1.8 to 1.9 s on a cool machine and 3.3 to 5.0 s when throttled. Replies were identical to the old code until the first rollover.

Methodology, gates and raw-data notes are in the VoiceLab README (`eval.py raven`). It also enforces the existing request byte cap. No extra model generation, database, summarization model, embeddings, or new dependencies are used. The newest user message is not clipped to fit; if it cannot fit or the tokenizer endpoints fail, interactive generation fails explicitly rather than silently guessing the token budget.

Only successful, non-truncated final responses commit an exchange. Failed, cancelled, or partial responses can remain visible in terminal scrollback but do not enter the next model context. Older turns can be omitted from the active payload and retained in the bounded session store until eviction.

`/status` reports stored/evicted turns, the last measured input token count and the number of history turns included/omitted. The TUI status bar shows the last input share of the runtime context, not the unused output budget. `/reset` clears conversation, prompt recall and last reply; it does not erase terminal scrollback or the OS clipboard. `/clear` only clears the screen. Closing Raven discards the session. Model switches preserve the session and invalidate model-specific usage telemetry.

Known limits: older context may be unavailable, no semantic retrieval or summarization is performed. Interactive sessions reuse the server slot's own prompt prefix in RAM for every model (`--cache-ram 0`, nothing on disk; the first turn is warmed in the background); follow-up replies can differ in wording from a run without reuse. Live multi-turn correctness and performance must be qualified on the actual local models; mocked tests do not prove model accuracy or tokenizer parity.

## Supported Platforms and Qualification Status

The live macOS results below were obtained before the Phase 00 structural refactor. V1 regression and live inference/terminal behavior must be qualified separately on the refactored code.

| Platform | Runtime Asset (`b13041`) | Qualification Status |
| --- | --- | --- |
| macOS (`arm64`) | Metal (`bin-macos-arm64.tar.gz`) | Prior live `llama-server` evaluation (Apple M2, 16 GB RAM); Advanced runtime measured on the same machine. V1 live requalification pending. |
| macOS (`x86_64`) | `bin-macos-x64.tar.gz` | Offline/mocked tests only (not live-verified on Intel macOS) |
| Linux (`x86_64`, `arm64`) | `bin-ubuntu-x64.tar.gz` / `bin-ubuntu-arm64.tar.gz` | Offline/mocked tests only (live Linux execution pending) |
| Windows (`x86_64`, `arm64`) | CPU-only (`bin-win-cpu-x64.zip` / `bin-win-cpu-arm64.zip`) | Offline/mocked tests only (live Windows execution pending) |

## Limitations

- **Offline knowledge limits:** Model answers may be incomplete, outdated or incorrect. The interface does not verify claims against live sources.
- **Cancelling a long prompt:** llama-server processes a prompt in blocks of up to 2,048 tokens and only notices a cancel between blocks. Raven returns control within about 0.2 s, but the server stays busy until the current block finishes: up to about 9 to 12 s for a 2,048-token block on an M2. Cancelling while the reply is being generated frees the server in about 0.2 s.
- **Ordinary chat TTFT overhead:** Conversation fitting adds local template/tokenizer requests and retained dialogue adds prefill work. The local-only path sends no tool schemas; actual latency and model quality must be measured on the target hardware.
- **Windows CPU-only build:** Windows downloads the pinned CPU-only `llama.cpp` archive to avoid GPU driver detection complexity; inference is slower than GPU-accelerated builds.
- **Unverified non-macOS hosts:** Windows Job Object orphan cleanup (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Windows Ctrl-C responsiveness, and Linux `LD_LIBRARY_PATH` runtime startup are implemented and covered by mocked unit tests, but have not yet been executed on live Linux or Windows hosts.

## Verification

For development guidance, see [AGENTS.md](AGENTS.md).

Run the installer first so the workspace-local terminal dependency (`prompt_toolkit 3.0.52`) is present, then run:

```sh
python3 -B -m unittest discover -s tests -v
```
