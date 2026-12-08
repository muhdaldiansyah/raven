# Raven

Raven is a minimal terminal interface for local intelligence with automatic native web search. It runs a local GGUF language model (default `Qwen3.5-4B-Q4_K_M.gguf`) through a managed `llama-server` (`llama.cpp` `b13041`) process using the Python standard library, `prompt_toolkit` for its inline scrollback terminal interface, and `ddgs` for bounded web search.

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

Installer options:

- `python3 install.py --dry-run` — print resolved downloads, checksums, and local package targets without writing files.
- `python3 install.py --force` — re-download and reinstall the pinned runtime, default model (preserves any custom GGUF file), and pinned search dependency.
- `python3 install.py --run` — install and launch Raven immediately.

## Usage

```sh
python3 run.py
python3 run.py "Explain TCP/IP."
python3 run.py --max-tokens 1024 "What is the latest llama.cpp release?"
```

- **Terminal interface:** Inline, scrollback-native terminal UI (no alternate screen, so native mouse scroll, text selection, and terminal history keep working) with a model-independent welcome banner, a live model status bar, streaming Markdown formatting (headings, emphasis, inline code, fenced code blocks, lists, blockquotes, tables, and citations), structured `Web search` activity/result lines with live spinner and elapsed time, auto-growing multiline composer, interactive `/` command menu, session-only prompt history (`Up`/`Down`), deterministic source links, and performance telemetry (with pure decode throughput separate from search latency). `Enter` sends, `Ctrl+J` / `Alt+Enter` / trailing `\` + `Enter` adds a newline, `Esc` or `Ctrl+C` cancels an active turn, `Ctrl+C` clears a non-empty draft (or exits when empty), and `Ctrl+L` clears the screen. `NO_COLOR` and ASCII-only terminals are supported. Non-TTY and single-prompt usage retain plain output. Visible history is session-only and never used as model context.
- **Automatic native web search:** Each turn runs statelessly with one native OpenAI-compatible `web_search` tool (`tool_choice: auto`, `parallel_tool_calls: false`). Ordinary questions complete in a single local inference call with no network access. When the model requests `web_search`, Raven validates the call strictly, runs at most one DDGS search inside an isolated bounded subprocess (5s HTTP timeout, 10s wall-clock deadline, max 5 snippet results, TLS verification enabled, no page fetching), sends normalized evidence to a second and final inference call (`tool_choice: none`), validates inline numbered citations against the turn's source map, and renders verified `Sources:` URLs deterministically. All tool context is discarded after the turn.
- **Privacy notice:** Model inference runs locally on loopback (`127.0.0.1`, `--offline`, `--no-webui`), but when web search is invoked, the validated search query is transmitted to external search services via DDGS. Raven never sends the full user prompt, conversation transcript, local files, or system prompt to search providers, and applies a conservative deterministic privacy guard to block obvious API keys, tokens, passwords, private keys, connection strings, and confidential markers before any network call.
- **Automatic lifecycle:** Raven manages at most one loopback-only `llama-server` process per workspace, starts it automatically, and cleans up both `llama-server` and any active search worker subprocess on exit, EOF, Ctrl-C, timeout, `SIGTERM`, or `SIGHUP`.
- **Interactive commands:** Type `/` to open the command menu: `/help` lists commands and shortcuts, `/clear` clears the screen, `/copy` copies the last response to the clipboard, `/model` opens the model and reasoning selector, `/status` shows session stats, and `/quit` or `/exit` exits. `Esc` or `Ctrl+C` cancels the active phase (model generation or web search) and returns to the prompt.
- **Output & limits:** All model and search text is sanitized before display (control characters escaped, newlines and tabs preserved); interactive TUI turns render formatted Markdown, while single-prompt and piped runs emit plain sanitized text. Output defaults to 2,048 tokens (`--max-tokens` accepts `1`–`4096`), prompts are bounded to 16 KiB, queries to 300 characters, snippets to 500 characters, and turns have a 180-second wall-clock timeout. Truncated responses exit with code `1`; cancelled runs exit with code `130`.

## Model Management

Download GGUF models yourself and place regular, complete model files directly in `models/`. Raven discovers them dynamically, without downloading or deleting weights. The installer preserves extra GGUF files. If there is no saved selection, the bundled Qwen filename is preferred when present; otherwise the first discovered filename in deterministic order is used.

Run `python3 run.py`, type `/model`, then:

- Up/Down selects an installed model, with the current model marked and file sizes shown.
- Left/Right selects Off, Auto, or On reasoning. Off is the default for a newly selected model; Auto delegates to llama.cpp's chat template, and On requests thinking. These are runtime modes, not guarantees of intelligence, token budgets, or reasoning support.
- Enter applies and saves the choice; Esc cancels without changing the active model. `/status` displays session statistics.

Raven retains the workspace lock, stops the old server before starting the new one, verifies readiness and server identity, then atomically saves `.raven/config.json`. A failed or cancelled switch attempts to restore the prior model; if restoration fails Raven exits rather than using a broken runtime. The welcome banner shows static application information only; the bottom status bar shows the candidate while loading and the active model after success or rollback. Existing visible scrollback and TUI prompt history remain unchanged. This main-branch release uses stateless model turns; conversation context is not sent to the model.

Raven checks explicit `chat_template_caps` metadata from the active local server's `/props` endpoint. If the runtime explicitly reports no thinking support, On is unavailable for the active model and a requested On switch to such a model is rejected. Missing metadata is labeled unverified, not inferred from a filename. Native web tools are withheld when the active template explicitly reports no tool-call support. Unknown capability and successful loading do not establish reliable tool calling or thinking. Custom models must be compatible with the installed llama.cpp build, its templates, and the fixed context size.

> **Custom GGUF trust boundary:** For the pinned default model, `install.py` verifies both expected byte size and SHA-256. Other local GGUFs receive basic header, readability and workspace containment checks; this does not establish provenance, full integrity, or native tool-calling compatibility. No split GGUF assembly or model downloader is included.


## Supported Platforms and Qualification Status

| Platform | Runtime Asset (`b13041`) | Qualification Status |
| --- | --- | --- |
| macOS (`arm64`) | Metal (`bin-macos-arm64.tar.gz`) | Offline tests + live `llama-server` & DDGS web search evaluated (Apple M2, 16 GB RAM) |
| macOS (`x86_64`) | `bin-macos-x64.tar.gz` | Offline/mocked tests only (not live-verified on Intel macOS) |
| Linux (`x86_64`, `arm64`) | `bin-ubuntu-x64.tar.gz` / `bin-ubuntu-arm64.tar.gz` | Offline/mocked tests only (live Linux execution pending) |
| Windows (`x86_64`, `arm64`) | CPU-only (`bin-win-cpu-x64.zip` / `bin-win-cpu-arm64.zip`) | Offline/mocked tests only (live Windows execution pending) |

## Limitations

- **External search provider variability:** DDGS relies on unauthenticated public search backends (`backend="auto"`, `region="us-en"`). Individual upstream engines may rate-limit, serve anti-bot challenges, or return empty results depending on network IP and query; when search returns no results or fails, Raven reports the limitation rather than retrying automatically.
- **Snippet-only retrieval & small-model grounding:** Web search retrieves up to 5 text snippets without fetching full pages. A 4B local model can occasionally conflate adjacent snippet details or omit a search on some non-English current-data queries.
- **Ordinary chat TTFT overhead:** Passing the native `web_search` tool schema via Qwen3.5's Jinja chat template with `--no-cache-prompt` adds prompt-prefill tokens (~458 tokens), increasing ordinary chat time-to-first-token on CPU/Metal compared to tool-free chat while preserving decode speed and memory footprint.
- **Windows CPU-only build:** Windows downloads the pinned CPU-only `llama.cpp` archive to avoid GPU driver detection complexity; inference is slower than GPU-accelerated builds.
- **Unverified non-macOS hosts:** Windows Job Object orphan cleanup (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Windows Ctrl-C responsiveness, and Linux `LD_LIBRARY_PATH` runtime startup are implemented and covered by mocked unit tests, but have not yet been executed on live Linux or Windows hosts.

## Verification

Run the installer first so workspace-local dependencies (`prompt_toolkit 3.0.52` and `ddgs 9.16.1`) are present, then run:

```sh
python3 -B -m unittest discover -s tests -v
```
