# Raven

Raven is a local terminal chatbot with optional read-only GitHub repository discovery. It runs Qwen3.5-4B through Kapitsa on macOS Apple Silicon and uses only the Python standard library at runtime.

## Install

Use Python 3.11 or later. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

Run `.venv/bin/raven` or activate the virtual environment to use `raven`. You can also run `python3 -m raven` from the checkout.

For managed inference, place the [Kapitsa v0.2.43](https://github.com/nace-ai/kapitsa/releases/tag/v0.2.43) executable at `bin/kapitsa/kapitsa` and the Qwen3.5-4B MLX 4-bit pack at `models/kapitsa/models/qwen3.5-4b-4bit/`. The pack needs the configuration, tokenizer, chat template, weights, MTP sidecar, and DFlash assets. Download these separately from the source checkout.

## Use

```sh
raven
raven "Explain what a language model is."
raven --max-tokens 1024 "Explain TCP/IP."
```

Terminal chat streams output. Raven retains up to eight recent complete turns within a 12,000-byte conversation budget. Use `/help` to list commands, `/reset` to clear the conversation, and `/quit` or `/exit` to leave. Ctrl-C interrupts a response or exits at the prompt. Chat defaults to 2,048 output tokens and accepts limits from 1 to 4,096.

Raven manages at most one Kapitsa server per workspace. To use an already running server, supply both options. Raven checks the active model ID and leaves that server running on exit.

```sh
raven --endpoint http://127.0.0.1:8081/v1/chat/completions --model MODEL_ID
```

## GitHub discovery

Install GitHub CLI and authenticate with `gh auth login --hostname github.com`. Raven uses that GitHub CLI credential and the access granted for the current session.

```sh
raven --github-owner YOUR-LOGIN
raven --github-repo OWNER/REPO "Show metadata for this repository."
```

Ask “List my repositories” or “How many repositories do I have?” with the owner grant. Lists include up to 200 owned repositories visible to the credential and mark partial results. Counts use GitHub's owner-scoped total. The repository grant permits metadata for one repository. Use `/chat` and `/github` to switch modes within a session with grants.

## Verification and changes

```sh
python3 -B -m unittest discover -s tests
```

Iteration 000 removed GitHub creation and pull request inspection, persistent memory, and structured requests. See the [iteration report](iterations/000-architectural-simplification/report.md) for the interface changes, verification, and limits.
