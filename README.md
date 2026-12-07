# Raven

Raven is a minimal terminal interface for local intelligence. It runs a local GGUF language model (default `Qwen3.5-4B-Q4_K_M.gguf`) through a managed `llama-server` (`llama.cpp` `b13041`) process using the Python standard library and prompt_toolkit for its fixed-bottom terminal interface.

## Prerequisites

- Python 3.12 or later with pip available. No virtual environment or manual package installation is required; the installer puts pinned `prompt_toolkit` (and its `wcwidth` dependency) in `.raven/`.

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

`install.py` detects your OS and CPU architecture, downloads the pinned `llama.cpp` release (`b13041`) into `bin/llama/` and `Qwen3.5-4B-Q4_K_M.gguf` from [ggml-org/Qwen3.5-4B-GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) into `models/` over HTTPS-only connections (including redirects), verifies expected sizes and SHA-256 checksums, and safely extracts the runtime archive.

Installer options:

- `python3 install.py --dry-run` — print resolved download URLs, sizes, and SHA-256 checksums without writing files.
- `python3 install.py --force` — re-download and reinstall the pinned runtime and default model (preserves any custom GGUF file).
- `python3 install.py --run` — install and launch Raven immediately.

## Usage

```sh
python3 run.py
python3 run.py "Explain TCP/IP."
python3 run.py --max-tokens 1024 "Explain TCP/IP."
```

- **Terminal interface:** Full-screen, fixed-bottom multiline input with a scrollable output area, actual model label, streaming, status and performance information. Enter sends, Alt+Enter adds a newline, Tab switches input/output focus and PgUp/PgDn scrolls. `NO_COLOR` is respected. Non-TTY and single-prompt usage retain plain output. The visible transcript is bounded, session-only, and never used as model context.
- **Stateless chat:** Each turn sends one independent inference request with no conversation history, persistent memory, or external tools.
- **Automatic lifecycle:** Raven manages at most one loopback-only (`127.0.0.1`, `--offline`, `--no-webui`) `llama-server` process per workspace, starts it automatically, and shuts it down on exit, EOF, Ctrl-C at the prompt, `SIGTERM`, or `SIGHUP`.
- **Interactive commands:** `/help` lists commands; `/quit` or `/exit` exits. Ctrl-C cancels an active response and returns to the prompt (or exits at the prompt).
- **Output & limits:** Responses stream as plain sanitized text (raw Markdown, preserving newlines and tabs). Output defaults to 2,048 tokens (`--max-tokens` accepts `1`–`4096`), prompts are bounded to 16 KiB, and requests have a 180-second wall-clock timeout. Truncated responses exit with code `1`; cancelled runs exit with code `130`.

## Replacing the Model

Raven uses the single `.gguf` file in `models/`. To use a different model:

1. Remove `models/Qwen3.5-4B-Q4_K_M.gguf` (keep only one `.gguf` file in `models/`).
2. Place your `.gguf` file in `models/` and run `python3 run.py`.

> **Custom GGUF trust boundary:** For the pinned default model, `install.py` verifies both expected byte size and SHA-256. For a differently named custom `.gguf`, Raven performs only basic structural (`GGUF` v1–v3 header), readability, and workspace path-containment checks; it does **not** verify model provenance, full file integrity, or inference compatibility with `llama-server`.

## Supported Platforms and Qualification Status

| Platform | Runtime Asset (`b13041`) | Qualification Status |
| --- | --- | --- |
| macOS (`arm64`) | Metal (`bin-macos-arm64.tar.gz`) | Offline tests + live `llama-server` qualified |
| macOS (`x86_64`) | `bin-macos-x64.tar.gz` | Offline/mocked tests only (not live-verified on Intel macOS) |
| Linux (`x86_64`, `arm64`) | `bin-ubuntu-x64.tar.gz` / `bin-ubuntu-arm64.tar.gz` | Offline/mocked tests only (live Linux execution pending) |
| Windows (`x86_64`, `arm64`) | CPU-only (`bin-win-cpu-x64.zip` / `bin-win-cpu-arm64.zip`) | Offline/mocked tests only (live Windows execution pending) |

## Limitations

- **TUI qualification:** Fixed-bottom layout, streaming, cancellation and next-turn behavior have been checked with prompt_toolkit's real renderer and a mocked model on Linux. Complete repository regression and real-model terminal qualification remain pending. The platform matrix describes the previous core implementation.

- **Windows CPU-only build:** Windows downloads the pinned CPU-only `llama.cpp` archive to avoid GPU driver detection complexity; inference is slower than GPU-accelerated builds.
- **Unverified non-macOS hosts:** Windows Job Object orphan cleanup (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Windows Ctrl-C responsiveness, and Linux `LD_LIBRARY_PATH` runtime startup are implemented and covered by mocked unit tests, but have not yet been executed on live Linux or Windows hosts.

## Verification

The fixed-bottom renderer test requires prompt_toolkit 3.0.52; it is skipped with an explicit reason if unavailable. Run the installer first for all tests.

```sh
python3 -B -m unittest discover -s tests -v
```
