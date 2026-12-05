# Raven

Raven is a lightweight local AI agent written in Python. It combines language models and tools to help users perform tasks on their own computers.

## Purpose

Raven explores how practical and reliable AI agents can be built with minimal software complexity and computational resources.

## Requirements

- macOS with Apple Silicon.
- Python 3.11 or later.
- Kapitsa and a compatible local language model.
- GitHub CLI (`gh`) for optional GitHub operations.

Raven has no mandatory third-party Python runtime dependencies.

## Installation

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

To make Raven available from any directory:

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/.venv/bin/raven" "$HOME/.local/bin/raven"
```

Ensure `$HOME/.local/bin` is included in your PATH.

### Runtime and model

The current reference runtime is [Kapitsa v0.2.43](https://github.com/nace-ai/kapitsa/releases/tag/v0.2.43), with Qwen3.5-4B MLX 4-bit.

Place the executable and required model assets in the following directories:

```text
bin/kapitsa/kapitsa
models/kapitsa/models/qwen3.5-4b-4bit/
```

The model directory must contain the required weights, configuration, tokenizer, chat template, MTP sidecar, and DFlash assets.

Runtime binaries and model assets are obtained separately and excluded from Git.

## Usage

```sh
raven                                       # interactive chat
raven "Explain gravity in simple terms."    # single prompt
raven --max-tokens 1024 "Explain TCP/IP."   # output limit (1-4096, default 2048)
python3 -m raven                            # same CLI from the checkout
```

Raven starts and stops its own Kapitsa server, allowing one per workspace, and streams responses in terminals. If Kapitsa or a model asset is missing, Raven stops with an error.

| Command | Description |
|---|---|
| `/help` | Show available commands |
| `/reset` | Clear conversation history |
| `/remember KEY VALUE` | Save or update a local chat fact |
| `/memory` | List saved local chat facts |
| `/forget KEY` | Remove a saved chat fact |
| `/quit`, `/exit` | Exit Raven |

Press Ctrl-C to interrupt an active response.

### Chat memory

Raven supports explicit, deterministic key-value memory for ordinary chat, stored privately at `~/.config/raven/memory/` (up to 32 facts, 512 bytes each, 4 KiB total). Manage facts interactively with `/remember KEY VALUE`, `/memory`, and `/forget KEY`. Saved facts are supplied only as data in chat mode—never in GitHub or tool-execution modes—and are never extracted automatically from replies. Pass `--no-memory` to run a chat session without saved memory. Do not store passwords or API tokens in chat memory.

### Existing model server

Connect to a compatible local inference server:

```sh
raven --endpoint http://127.0.0.1:8081/v1/chat/completions --model MODEL_ID
```

External servers remain under their original owner's control.

### GitHub

Raven reuses your authenticated GitHub CLI (`gh`) session—no `.env` file or plaintext token is needed. Sign in once if you have not already:

```sh
gh auth login --hostname github.com
gh auth status
```

| Command | Capability |
|---|---|
| `raven --github-owner YOUR-LOGIN` | List and count owned repositories |
| `raven --github-repo OWNER/REPO` | Inspect repository metadata and open pull requests |
| `raven --github-create YOUR-LOGIN` | Create a private repository with confirmation |

Repository creation requires explicit interactive confirmation. Uncertain mutations are not automatically retried. Unsupported or out-of-scope GitHub requests are blocked before execution with explicit refusal reasons.

Use `/chat` and `/github` to switch between conversation and GitHub operations.

To launch interactive `raven` with your default GitHub grants automatically, add a shell function to `~/.zshrc` (replace `YOUR-LOGIN` with your GitHub username) and run `source ~/.zshrc`:

```zsh
raven() {
  if (( $# == 0 )) && [[ -t 0 && -t 1 ]]; then
    command raven --github-owner YOUR-LOGIN --github-create YOUR-LOGIN
  else
    command raven "$@"
  fi
}
```

Passing arguments (such as `raven "Hello"`, `raven --request ...`, or `raven --github-repo OWNER/REPO`) forwards directly to `raven` unchanged.

### Structured requests

```sh
raven --request request.json
```

Structured requests support output contracts, scoped file access, deterministic operations, explicit fact storage, and checkpoint recovery.

Checkpointed model requests require a stable external local endpoint and model ID.

## Verification

```sh
python3 -B -m unittest discover -s tests
```

All 81 offline tests pass on macOS Apple Silicon. They use fixtures and a stand-in server, so they need no model, network, or GitHub credential.

Verified live with Kapitsa and the reference model: managed startup, inference, and shutdown; rejection of a second managed server in the same workspace; recovery of a server orphaned by SIGKILL; and an external server left running. GitHub read-only operations have been verified live.

GitHub repository creation has been tested using fixtures, but not through a live mutation.

## Limitations

- Raven is in early development and supports a limited set of operations.
- Language models can produce incorrect information. Structural validation does not guarantee semantic correctness.
- GitHub operations require network access.
- Following forced termination, a managed inference server may remain running until the next Raven startup or manual shutdown. Automatic recovery requires verified process ownership and retains a residual process identity race on macOS.

## Acknowledgements

Raven builds on the contributions of AI researchers, model developers, and the open-source software community.

Third-party runtimes, models, and tools remain subject to their respective licenses.