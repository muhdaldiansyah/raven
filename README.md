# Raven

*There is always a better way to understand.*

Raven is a minimal terminal interface for local intelligence with automatic native web search. It runs a local GGUF language model through a managed `llama-server` (`llama.cpp` `b13041`) process using the Python standard library, `prompt_toolkit` for its inline scrollback terminal interface, and `ddgs` for bounded web search. The Default model is `Qwen3.5-4B-Q4_K_M.gguf`, which the installer downloads. The optional Advanced model, Qwen4-35B-A3B (AD-IQ2-PLE4-Mixed-v1, two GGUF shards), is never downloaded by Raven and is used only when you select it.

## Prerequisites

- Python 3.12 or later with pip available. No virtual environment or manual package installation is required; the installer places pinned `prompt_toolkit` (`3.0.52`) and `ddgs` (`9.16.1`, with its transitive dependencies) inside `.raven/` without modifying global Python packages.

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

`install.py` detects your OS and CPU architecture, downloads the pinned `llama.cpp` release (`b13041`) into `bin/llama/` and `Qwen3.5-4B-Q4_K_M.gguf` from [ggml-org/Qwen3.5-4B-GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) into `models/` over HTTPS-only connections (including redirects), verifies expected sizes and SHA-256 checksums, safely extracts the runtime archive, and installs the workspace-local TUI and web search packages into `.raven/`.

Hardware-aware recommendations (WhichLLM 0.6.10, isolated workspace environment) are paused while the selector offers only Default, Advanced and Custom; `python3 install.py --advisor` still prepares them. Discovery runs only during installation, not normal startup. It does not download recommended model weights or switch models. If the optional dependency or discovery fails, Default, Advanced and Custom are unaffected. Recommendation cache entries expire after seven days; rerun the installer to refresh expired entries. The advisor's source-only dependency dbgpu is pinned to 2025.12 and built inside the optional environment. Estimates are not measured Raven performance. Raven records bounded local decode observations from successful non-search interactive turns, without storing prompts or replies. After at least three qualifying observations, /status and the local selector show median observed tok/s separately; ranking remains estimate-based. The selector browses cached recommendations offline. A separate explicit confirmation is required for network access and model acquisition.

Installer options:

- `python3 install.py --dry-run` — print resolved downloads, checksums, and local package targets without writing files.
- `python3 install.py --force` — re-download and reinstall the pinned runtime, default model (preserves any custom GGUF file), and pinned search dependency.
- `python3 install.py --advisor` — also run optional WhichLLM setup and discovery (off by default; `--skip-advisor` is accepted and has no effect).
- `python3 install.py --run` — install and launch Raven immediately.

## Usage

```sh
python3 run.py
python3 run.py "Explain TCP/IP."
python3 run.py --max-tokens 1024 "What is the latest llama.cpp release?"
```

- **Terminal interface:** Inline, scrollback-native terminal UI (no alternate screen, so native mouse scroll, text selection, and terminal history keep working) with a model-independent welcome banner, a live model status bar, streaming Markdown formatting (headings, emphasis, inline code, fenced code blocks, lists, blockquotes, tables, and citations), structured `Web search` activity/result lines with live spinner and elapsed time, auto-growing multiline composer, interactive `/` command menu, session-only prompt history (`Up`/`Down`), deterministic source links, and performance telemetry (with pure decode throughput separate from search latency). `Enter` sends, `Ctrl+J` / `Alt+Enter` / trailing `\` + `Enter` adds a newline, `Esc` or `Ctrl+C` cancels an active turn, `Ctrl+C` clears a non-empty draft (or exits when empty), and `Ctrl+L` clears the screen. `NO_COLOR` and ASCII-only terminals are supported. Non-TTY and single-prompt usage retain plain output. Interactive conversation context is RAM-only, independent of visible terminal scrollback and prompt recall. Single-prompt usage remains stateless.
- **Automatic native web search and page reading:** Ordinary questions are offered one native OpenAI-compatible `web_search` tool (`tool_choice: auto`, `parallel_tool_calls: false`) and complete in a single local inference call with no network access. When the model requests `web_search`, Raven validates the call strictly and runs at most one DDGS search per turn inside an isolated bounded subprocess (5s HTTP timeout, 10s wall-clock deadline, max 5 snippet results, TLS verification enabled). The model may then read a result with `web_fetch` (by its numeric id, or a URL the user wrote) and locate further details of a page already read with `web_find`, which uses no network. A turn makes at most three tool calls and four inference calls, reads at most two pages and eight HTTP requests (redirects included), and offers only the tools still permitted; the final call uses `tool_choice: none`. Pages are fetched and parsed in an isolated `python -I` worker: public HTTP(S) on default ports only, every DNS answer must be public and the connection is pinned to the checked address, at most three same-site redirects, 2 MiB bodies, 12s deadline, no cookies, proxies or compression. Only a search hit shown this turn, a URL in the current message, or a source already shown earlier in the conversation can be read; model-written or page-supplied URLs are refused, and no further search is offered once page text has been read. Page text is neutralized, marked untrusted and never treated as instructions. Raven validates inline numbered citations against the turn's source map and renders verified `Sources:` URLs deterministically. Citations to unknown sources are removed and counted. An answer that used web evidence without citing it, or that followed a failed retrieval, is shown with a fixed unverified warning and stays marked as unverified in conversation history. When retrieval fails and no evidence or tools remain, Raven replies with a fixed limitation message without another model call, so the model cannot guess. Raw tool calls are discarded after the turn; bounded source snapshots can be retained with completed exchanges for historical follow-ups.
- **Privacy notice:** Model inference runs locally on loopback (`127.0.0.1`, `--offline`, `--no-webui`), but when web search is invoked, the validated search query is transmitted to external search services via DDGS, and reading a page sends one direct request to that page's site. Raven never sends the full conversation transcript, local files, or system prompt to search providers. With prior conversation history, a generated search query must be a contiguous phrase in the current user message (case and whitespace normalized); otherwise Raven blocks the request and asks the user to restate the public search keywords. A deterministic privacy guard blocks recognizable credentials and confidential markers; it cannot identify all sensitive information.
- **Automatic lifecycle:** Raven manages at most one loopback-only `llama-server` process per workspace, starts it automatically, and cleans up both `llama-server` and any active search worker subprocess on exit, EOF, Ctrl-C, timeout, `SIGTERM`, or `SIGHUP`.
- **Interactive commands:** Type `/` to open the command menu: `/help` lists commands and shortcuts, `/clear` clears the screen without resetting context, `/reset` starts a fresh conversation, `/copy` copies the last response to the clipboard, `/model` opens the model and reasoning selector, `/status` shows session stats, and `/quit` or `/exit` exits. `Esc` or `Ctrl+C` cancels the active phase (model generation or web search) and returns to the prompt.
- **Output & limits:** All model and search text is sanitized before display (control characters escaped, newlines and tabs preserved); interactive TUI turns render formatted Markdown, while single-prompt and piped runs emit plain sanitized text. Output defaults to 2,048 tokens (`--max-tokens` accepts `1`–`4096`), prompts are bounded to 16 KiB, queries to 300 characters, snippets to 500 characters, and turns have a 180-second wall-clock timeout (600 seconds for the slower Advanced Qwen4 runtime). The output cap never exceeds half of the active context window. Truncated responses exit with code `1`; cancelled runs exit with code `130`.

## Model Management

Download GGUF models yourself and place regular, complete model files directly in `models/`. Raven discovers them dynamically, without downloading or deleting weights. The installer preserves extra GGUF files. A split model named `NAME-00001-of-0000N.gguf` … `NAME-0000N-of-0000N.gguf` is one logical model: it is listed and selected by its first shard, every shard is header-checked, and it is loadable only when all shards are present. A secondary shard is never loadable on its own; an incomplete set is reported. If there is no valid saved selection, Default (Qwen3.5-4B) is used when it is complete, otherwise the first other discovered model in deterministic order. Advanced is never chosen automatically, even when its files are present; an existing saved selection (including Qwen4) is kept. `.raven/config.json` stores the model filename and reasoning mode, so no migration was needed.

Run `python3 run.py`, type `/model`, then:

- Up/Down selects **Default** (Qwen3.5-4B Q4_K_M, everyday intelligence), **Advanced** (Qwen4-35B-A3B AD-IQ2-PLE4-Mixed-v1, more demanding tasks, low-memory runtime) or **Custom** (your own GGUF models: every complete installed model; incomplete split models are listed as not loadable). Enter opens the category. An empty category explains whether the model is missing or incomplete. Advanced is larger but not claimed to be more accurate than Default; it is subject to model capability and available memory.
- Up/Down selects an installed model, with the current model marked and the total size of all its shards shown.
- Left/Right selects Off, Auto, or On reasoning. Off is the default for a newly selected model; Auto delegates to llama.cpp's chat template, and On requests thinking. These are runtime modes, not guarantees of intelligence, token budgets, or reasoning support.
- Enter applies and saves a local choice; Esc returns to categories or cancels without changing the active model. `/status` displays session statistics.

Each model starts with a deterministic runtime profile chosen from its GGUF architecture (no probing). Advanced (Qwen4, `qwen4exp`) uses the measured low-memory profile, measured on an Apple M2 with 16 GB RAM: weights stay memory-mapped in the reclaimable file cache and decode on the CPU, Metal is used only for prefill batches of 256 tokens or more, the 10.7 GiB per-layer embedding table is read row by row, and the in-RAM prompt prefix is reused between requests. It refuses to start while macOS reports elevated memory pressure. Other models, including Default, use the generic llama.cpp settings. If Advanced or Custom cannot start, interactive Raven explains why and asks before starting Default for that session; it never falls back silently, never falls back from Default itself, and does not change the saved selection. If Default is missing or damaged, run the installer (`--force` to re-download).

Raven retains the workspace lock, stops the old server before starting the new one, verifies readiness and server identity, then atomically saves `.raven/config.json`. A failed or cancelled switch attempts to restore the prior model; if restoration fails Raven exits rather than using a broken runtime. The welcome banner shows static application information only; the bottom status bar shows the candidate while loading and the active model after success or rollback. Existing visible scrollback and TUI prompt history remain unchanged. Completed conversation turns stay in RAM when changing models or reasoning mode. The new model renders and tokenizes the context independently.

Raven checks explicit `chat_template_caps` metadata from the active local server's `/props` endpoint. If the runtime explicitly reports no thinking support, On is unavailable for the active model and a requested On switch to such a model is rejected. Missing metadata is labeled unverified, not inferred from a filename. Native web tools are withheld when the active template explicitly reports no tool-call support. Unknown capability and successful loading do not establish reliable tool calling or thinking. Custom models must be compatible with the installed llama.cpp build and its templates.

> **Custom GGUF trust boundary:** For the pinned default model, `install.py` verifies both expected byte size and SHA-256. Other local GGUFs receive basic header, readability and workspace containment checks; this does not establish provenance, full integrity, or native tool-calling compatibility. Recommended downloads are restricted to public ungated single-file GGUF artifacts, resolved to a commit SHA with exact size and LFS SHA-256 metadata. The file is staged privately, checked for integrity, known architecture and context, and published without overwriting existing files. Current hardware is rechecked before activation; failed activation uses existing rollback. This is not a guarantee of model quality or safety. Split GGUF sets are used in place; they are never merged or rewritten.


## Conversation Context V1

Interactive Raven retains up to 64 complete user/assistant exchanges and 256 KiB of serialized dialogue and source snapshots in RAM. Before each generation, it uses the active local server's `/apply-template` and `/tokenize` endpoints to fit a chronological suffix of whole exchanges into the context window the server reports in `/props` (8,192 tokens for the current profiles), reserving the requested output cap plus a 256-token margin. It also enforces the existing request byte cap. No extra model generation, database, summarization model, embeddings, or new dependencies are used. The newest user message is not clipped to fit; if it cannot fit or the tokenizer endpoints fail, interactive generation fails explicitly rather than silently guessing the token budget.

Only successful, non-truncated final responses commit an exchange. Failed, cancelled, or partial responses can remain visible in terminal scrollback but do not enter the next model context. Older turns can be omitted from the active payload and retained in the bounded session store until eviction. Historical web snippets, timestamped when retrieved, are optional context and are never treated as fresh verification. Source IDs are unique across turn attempts within the session. Only exposed historical snapshots can produce validated historical source links; normal numeric brackets are preserved on non-search follow-ups. New search responses retain the existing current-evidence-only citation validation.

`/status` reports stored/evicted turns, the last measured input token count and the number of history turns included/omitted. The TUI status bar shows the last input share of the runtime context, not the unused output budget. `/reset` clears conversation, historical sources, prompt recall and last reply; it does not erase terminal scrollback or the OS clipboard. `/clear` only clears the screen. Closing Raven discards the session. Model switches preserve the session and invalidate model-specific usage telemetry.

Known limits: older context may be unavailable, no semantic retrieval or summarization is performed, and historical evidence is omitted if it does not fit alongside the chosen dialogue. Explicit public keywords are required for new searches based on prior conversation. Interactive sessions reuse the server slot's own prompt prefix in RAM for every model (`--cache-ram 0`, nothing on disk; the first turn is warmed in the background); follow-up replies can differ in wording from a run without reuse. Live multi-turn correctness and performance must be qualified on the actual local models; mocked tests do not prove model accuracy or tokenizer parity.

## Supported Platforms and Qualification Status

The live macOS results below were obtained before the Phase 00 structural refactor. The refactored code is covered by the Linux regression suite; live inference, native search, and terminal behavior on actual hardware must be rechecked separately.

| Platform | Runtime Asset (`b13041`) | Qualification Status |
| --- | --- | --- |
| macOS (`arm64`) | Metal (`bin-macos-arm64.tar.gz`) | Offline tests + live `llama-server` & DDGS web search evaluated (Apple M2, 16 GB RAM); Advanced (Qwen4) runtime qualified on the same machine |
| macOS (`x86_64`) | `bin-macos-x64.tar.gz` | Offline/mocked tests only (not live-verified on Intel macOS) |
| Linux (`x86_64`, `arm64`) | `bin-ubuntu-x64.tar.gz` / `bin-ubuntu-arm64.tar.gz` | Offline/mocked tests only (live Linux execution pending) |
| Windows (`x86_64`, `arm64`) | CPU-only (`bin-win-cpu-x64.zip` / `bin-win-cpu-arm64.zip`) | Offline/mocked tests only (live Windows execution pending) |

## Limitations

- **External search provider variability:** DDGS relies on unauthenticated public search backends (`backend="auto"`, `region="us-en"`). Individual upstream engines may rate-limit, serve anti-bot challenges, or return empty results depending on network IP and query; when search returns no results or fails, Raven reports the limitation rather than retrying automatically.
- **Lexical page reading & small-model grounding:** Page passages are selected by keyword overlap, not semantic retrieval; JavaScript-rendered pages, PDFs and sites that refuse automated requests cannot be read. A 4B local model can occasionally conflate adjacent details, skip reading when snippets look sufficient, or omit a search on some non-English current-data queries.
- **Ordinary chat TTFT overhead:** Conversation fitting adds local template/tokenizer requests and retained dialogue adds prefill work. Passing the native `web_search` tool schema via Qwen3.5's Jinja chat template with `--no-cache-prompt` adds prompt-prefill tokens (~458 tokens), increasing ordinary chat time-to-first-token on CPU/Metal compared to tool-free chat while preserving decode speed and memory footprint.
- **Windows CPU-only build:** Windows downloads the pinned CPU-only `llama.cpp` archive to avoid GPU driver detection complexity; inference is slower than GPU-accelerated builds.
- **Unverified non-macOS hosts:** Windows Job Object orphan cleanup (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Windows Ctrl-C responsiveness, and Linux `LD_LIBRARY_PATH` runtime startup are implemented and covered by mocked unit tests, but have not yet been executed on live Linux or Windows hosts.

## Verification

For development guidance, see [AGENTS.md](AGENTS.md).

Run the installer first so workspace-local dependencies (`prompt_toolkit 3.0.52` and `ddgs 9.16.1`) are present, then run:

```sh
python3 -B -m unittest discover -s tests -v
```
