# Raven

Raven is a lightweight local AI agent written in Python. It supports conversation, scoped file access, structured output, and deterministic operations. Inference runs on your computer through Kapitsa or llama.cpp.

## Install

Use Python 3.11 or later. From the repository root, install Raven into a virtual environment in editable mode so it can find the assets in this checkout.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

To run `raven` from any directory, link the entry point into a directory on your PATH. This example uses `~/.local/bin`.

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/.venv/bin/raven" "$HOME/.local/bin/raven"
```

### Local models and runtimes

Supply one compatible runtime and model. Raven keeps these files in the Git-ignored `bin/` and `models/` directories.

| Runtime | Workspace setup |
|---|---|
| llama.cpp | Place `llama-server` and its required libraries under `bin/`. Put a GGUF file in `models/`. The reference model is Qwen3.5-4B Q4_K_M. |
| Kapitsa | On Apple Silicon, place the executable at `bin/kapitsa/kapitsa`. Put the Qwen3.5-4B MLX 4-bit pack in `models/kapitsa/models/qwen3.5-4b-4bit/`, with its configuration, tokenizer, chat template, MTP sidecar, and `dflash2/` directory. |

On Apple Silicon, Raven selects Kapitsa when its local executable is present. Otherwise it selects llama.cpp. An explicit engine flag or GGUF path overrides that choice. Missing assets produce a startup error. Kapitsa uses `models/kapitsa/` for its home and cache. GGUF and MLX are separate model formats. [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases) · [Kapitsa v0.2.40](https://github.com/nace-ai/kapitsa/releases/tag/v0.2.40)

## Usage

```sh
raven
raven "Explain gravity in simple terms."
raven --max-tokens 1024 "Explain how TCP/IP works."
raven --engine kapitsa
raven --engine llama
raven --gguf models/another-model.gguf
```

Raven starts a managed server on loopback and shuts it down when the session closes (including normal exit, EOF, `SIGTERM`, `SIGHUP`, startup failure, or cancellation). Each workspace permits one managed server at a time without running a separate monitoring daemon or watchdog process. The managed server inherits `.raven/server.lock` and Raven writes a private ownership record to `.raven/server.json`. If Raven is forcibly killed (`SIGKILL`), the surviving server keeps `.raven/server.lock` held and continues running until you stop it manually or start Raven again; orphan recovery occurs on the next managed Raven startup (not immediately after the crash). On that next startup, Raven prevents duplicate loading and verifies the recorded PID, session PGID, UID, kernel creation timestamp, executable path, port, and random session alias before stopping the confirmed orphan (using `pidfd_open`/`pidfd_send_signal` on Linux, and immediate re-verification before signaling on macOS), or fails closed with a conflict error if ownership cannot be proven. Ordinary prompts stream in interactive chat and when you run a single `raven "..."` prompt at a terminal. A single prompt sent to a pipe is buffered.

Ordinary chat uses a default output limit of 2,048 tokens (configurable with `--max-tokens N` from 1 to 4,096) and a 180-second deadline. If a chat reply reaches that token limit, Raven preserves any safe generated text, marks the reply as truncated on stderr, exits non-zero, and does not save the turn into conversation history. Completed terminal replies show elapsed time, input and output token counts, and cached input tokens when reused. The tested llama.cpp build also supplies decode speed in `tok/s`. Ctrl-C cancels an active reply or exits at the prompt. Interrupted streams are marked incomplete. Use `/help` for commands and `/quit` or `/exit` to leave.

On color terminals, Markdown headings, bullets, bold text, and code get simple formatting as the reply streams. Set `NO_COLOR=1` to display the literal Markdown.

A session keeps up to eight completed user and assistant pairs in memory. Raven keeps earlier turns only when the retained text and current prompt fit within a 12,000-byte history budget. Failed turns are discarded. `/reset` clears conversation history. Server caches follow the inference runtime's retention settings. Ordinary chat uses supplied text. Scoped file access uses a separate JSON request.

From the checkout, `python3 -m raven` uses the same CLI. `python3 run.py` defaults to llama.cpp for compatibility. Use `--server PATH` to select an explicit llama-server executable.

### Existing model server

An explicitly selected external server stays under its original owner's control. Supply a literal HTTP loopback endpoint and the active model ID. This mode expects a server that accepts local requests without credentials.

```sh
raven --endpoint http://127.0.0.1:8081/v1/chat/completions --model qwen3.5-4b
```

Live replies require SSE with a finish reason, final token usage, and a `[DONE]` marker. A compatible JSON reply is displayed after it completes.

### JSON requests

Run `raven --request request.json` or use `--request -` to read stdin. Standard output contains one JSON result. Schema-constrained requests use a supported subset of JSON Schema. Structural validation checks format. The values can still be wrong.

```json
{
  "op": "ask",
  "prompt": "Return Tokyo as the capital.",
  "schema": {
    "type": "object",
    "properties": {"capital": {"type": "string"}},
    "required": ["capital"],
    "additionalProperties": false
  }
}
```

For an `ask` request with file grants, set `files.root` to an absolute directory. List allowed relative read paths in `files.read`, or authorize a new file with `files.write.path` and `files.write.exact`. Raven also accepts exact-response contracts. Operations such as `calculate`, `select`, `correct`, `recall`, and `ack` run without a model. Checkpointed model requests require an explicit endpoint and stable model ID across invocations. A saved result can be replayed while that endpoint is offline.

## GitHub

GitHub mode uses the optional GitHub CLI. Install `gh` and authenticate with `gh auth login --hostname github.com`. Start Raven with the grants you want to use.

| Command | Example request |
|---|---|
| `raven --github-owner YOUR-LOGIN` | List my GitHub repositories. How many repositories do I own? |
| `raven --github-repo OWNER/REPO` | Tell me about this repository. |
| `raven --github-repo OWNER/REPO` | Which pull requests are open in this repository? |
| `raven --github-create YOUR-LOGIN` | Create a private repository named ai-experiment. |

The owner grant uses `gh repo list` to list up to 200 visible repositories owned by the granted account (marking partial results when GitHub has more). Asking how many repositories there are queries only the owned total without downloading the list. The repository grant reads metadata through `gh repo view` and up to 20 open pull requests for one repository (without following renames), including review status when GitHub supplies it. Partial lists are marked. Subprocess stderr is read within a 16 KiB bound only for internal error classification and is never echoed.

Creation requires your active GitHub.com personal login and an interactive terminal. Raven shows the exact owner, name, and private visibility before reading one fresh line directly from the terminal descriptor under a separate confirmation timeout (up to 60 seconds), then starts a fresh bounded time budget (up to 20 seconds) for the confirmed GraphQL mutation and independent `gh repo view` readback. Because confirmation and mutation execution use separate time budgets, total wall time for a confirmed creation can exceed the initial request deadline. If remaining time is insufficient, Raven declines to send the mutation. An uncertain attempt is reconciled without an automatic retry. Creation has been tested with fixtures and PTY checks.

GitHub mode buffers the proposal (keeping the 384-token tool-selection limit) and displays validated results. Use `/help` to see the grants, `/chat` for streaming conversation, and `/github` to switch back. Ordinary `raven` sessions work without `gh`.

## Verification

| Environment | Verified |
|---|---|
| macOS Apple Silicon | 73 offline tests (including PTY confirmation and crash-recovery/ownership-safety tests). Live Qwen3.5-4B checks with Kapitsa v0.2.40 and llama.cpp `c94333133` (normal lifecycle, `SIGKILL` orphan recovery, external-server preservation, long/truncated chat, GitHub read-only checks against native `gh`), and mutation fixtures |
| Ubuntu 24.04.4 LTS ARM64 in Colima | 73 offline tests (Python 3.12.3, including Linux `/proc` crash-recovery and PTY confirmation tests) and an earlier live llama.cpp b12755 launch, prompt, and shutdown |

The Ubuntu test used the ARM64 CPU release and required `libgomp1`. Automatic orphan verification uses native kernel APIs on macOS and `/proc` on Linux; other Unix platforms fail closed on `.raven/server.lock` without terminating unverified processes. macOS Intel, other Linux environments, and native Windows were outside this test scope.

```sh
python3 -B -m unittest discover -s tests
```
