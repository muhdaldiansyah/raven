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

- **Terminal interface:** Inline, scrollback-native terminal UI (no alternate screen, so native mouse scroll, text selection, and terminal history keep working) with a welcome header, streaming Markdown formatting (headings, emphasis, inline code, fenced code blocks, lists, blockquotes, tables, and citations), structured `Web search` activity/result lines with live spinner and elapsed time, auto-growing multiline composer, interactive `/` command menu, session-only prompt history (`Up`/`Down`), deterministic source links, and performance telemetry (with pure decode throughput separate from search latency). `Enter` sends, `Ctrl+J` / `Alt+Enter` / trailing `\` + `Enter` adds a newline, `Esc` or `Ctrl+C` cancels an active turn, `Ctrl+C` clears a non-empty draft (or exits when empty), and `Ctrl+L` clears the screen. `NO_COLOR` and ASCII-only terminals are supported. Non-TTY and single-prompt usage retain plain output. Interactive conversation context is stored only in RAM: up to six complete turns and 24 KiB, further reduced to fit the model context. Single-prompt usage remains stateless.
- **Web access (unqualified candidate):** Each turn has its own tool budgets, with two native tools, `web_search` and `web_fetch`. Ordinary questions use one local inference call and no network. A turn is limited to 3 tool calls, 4 inference calls, 4 search invocations and 8 page requests. `web_fetch` reads only search results, URLs you typed, and Hacker News when you name it; it reads HTML, JSON, RSS/Atom, Markdown and plain text, and searches inside a page already read without downloading it again. Interactive sessions retain up to 15 source IDs and five cached documents; IDs are not reused before reset. Cached documents expire after five minutes and are invalidated by explicit recency/refresh wording. Only previously exposed sources still represented in model context may be used again; an evicted or context-trimmed source may need to be rediscovered. Historical excerpts are snapshots, not proof of current facts. No PDF, JavaScript or logins.
- **Web safety:** Pages are fetched and parsed in an isolated subprocess: public addresses only, the connection pinned to the checked address, TLS verified, no cookies or proxies, redirects limited to the same site. After web content has been read in the current turn, no new search query is sent. Once conversation history exists, new search queries must be contiguous text from the current user message (case and whitespace normalized); restate explicit keywords when necessary. Previous conversation and retrieved content are not automatically sent to a search provider. Citations that match no exposed source and links not found in known text are removed. Newly retrieved web answers without a citation to current evidence are displayed with an explicit unverified-answer warning, rather than discarded or assigned a fabricated citation. Prior-evidence-only answers still rely on model citation behavior. Grounded answers stream through incremental citation and link filters, with a short initial hold while tool calls remain possible. Citation status is shown after the answer; a late tool call after the hold has released is rejected rather than dispatched. A valid citation does not prove the source supports the claim.
- **Privacy notice:** Model inference runs locally on loopback (`127.0.0.1`, `--offline`, `--no-webui`). Search queries go to external search services via DDGS, and pages you or the model open see an ordinary request from your IP address. A pattern-based guard blocks obvious keys, tokens, passwords and confidential markers; it cannot recognise all private text.
- **Automatic lifecycle:** Raven manages at most one loopback-only `llama-server` process per workspace, starts it automatically, and cleans up both `llama-server` and any active search worker subprocess on exit, EOF, Ctrl-C, timeout, `SIGTERM`, or `SIGHUP`.
- **Interactive commands:** Type `/` to open the command menu: `/help` lists commands and shortcuts, `/clear` clears the screen without forgetting the session, `/reset` clears conversation context, cached evidence, prompt recall and the last reply (terminal scrollback is not erased), `/copy` copies the last response to the clipboard, `/model` shows active model and session stats, and `/quit` or `/exit` exits. `Esc` or `Ctrl+C` cancels the active phase (model generation or web search) and returns to the prompt.
- **Output & limits:** All model and search text is sanitized before display (control characters escaped, newlines and tabs preserved); interactive TUI turns render formatted Markdown, while single-prompt and piped runs emit plain sanitized text. Output defaults to 2,048 tokens (`--max-tokens` accepts `1`–`4096`), prompts are bounded to 16 KiB, queries to 300 characters, snippets to 500 characters, and turns have a 180-second wall-clock timeout. Truncated responses exit with code `1`; cancelled runs exit with code `130`.

## Conversation Harness v1 (candidate)

Example: ask `Check Hacker News`, then `Which story is most interesting?`, then `Explain the second one`. Raven includes recent complete exchanges and retained source excerpts in the local model context. If a follow-up needs a new internet search, name the topic explicitly; the search gate does not send earlier dialogue to a provider. Links inside fetched pages are not automatically authorized as new fetch targets. Cancellation, model errors and truncated replies do not commit conversation state. These changes are an unqualified implementation candidate; offline regression and live local-model tests must be completed before merging.

## Replacing the Model

Raven uses the single `.gguf` file in `models/`. To use a different model:

1. Remove `models/Qwen3.5-4B-Q4_K_M.gguf` (keep only one `.gguf` file in `models/`).
2. Place your `.gguf` file in `models/` and run `python3 run.py`.

> **Custom GGUF trust boundary:** For the pinned default model, `install.py` verifies both expected byte size and SHA-256. For a differently named custom `.gguf`, Raven performs only basic structural (`GGUF` v1–v3 header), readability, and workspace path-containment checks; it does **not** verify model provenance, full file integrity, or native tool-calling compatibility with `llama-server`.

## Supported Platforms and Qualification Status

| Platform | Runtime Asset (`b13041`) | Qualification Status |
| --- | --- | --- |
| macOS (`arm64`) | Metal (`bin-macos-arm64.tar.gz`) | Offline tests + live `llama-server` & DDGS web search evaluated (Apple M2, 16 GB RAM) |
| macOS (`x86_64`) | `bin-macos-x64.tar.gz` | Offline/mocked tests only (not live-verified on Intel macOS) |
| Linux (`x86_64`, `arm64`) | `bin-ubuntu-x64.tar.gz` / `bin-ubuntu-arm64.tar.gz` | Offline/mocked tests only (live Linux execution pending) |
| Windows (`x86_64`, `arm64`) | CPU-only (`bin-win-cpu-x64.zip` / `bin-win-cpu-arm64.zip`) | Offline/mocked tests only (live Windows execution pending) |

## Limitations

- **External search provider variability:** DDGS relies on unauthenticated public backends and often returns nothing or times out. One bounded fallback is attempted; the limitation is then reported.
- **Small-model grounding:** A 4B local model can misread evidence, omit a citation, or skip a search it should have made.
- **Qualification status:** The web tools are not qualified. Routing, answer accuracy and performance have not been evaluated, and Linux and Windows are untested for them.
- **Ordinary chat TTFT overhead:** The two web tool schemas are part of every prompt, so ordinary chat spends more time on prompt prefill than tool-free chat. The cost of the second schema has not been measured against the earlier one-tool release.
- **Windows CPU-only build:** Windows downloads the pinned CPU-only `llama.cpp` archive to avoid GPU driver detection complexity; inference is slower than GPU-accelerated builds.
- **Unverified non-macOS hosts:** Windows Job Object orphan cleanup (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Windows Ctrl-C responsiveness, and Linux `LD_LIBRARY_PATH` runtime startup are implemented and covered by mocked unit tests, but have not yet been executed on live Linux or Windows hosts.

## Verification

Run the installer first so workspace-local dependencies (`prompt_toolkit 3.0.52` and `ddgs 9.16.1`) are present, then run:

```sh
python3 -B -m unittest discover -s tests -v
```
