# Raven

Raven is a minimal local terminal chat client. It runs Qwen3.5-4B through Kapitsa on macOS Apple Silicon and uses only the Python standard library at runtime.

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

Terminal chat streams output and handles each prompt independently without conversation history, persistent memory, or external tools. Use `/help` to list commands and `/quit` or `/exit` to leave. Ctrl-C interrupts a response or exits at the prompt. Output defaults to 2,048 tokens and accepts limits from 1 to 4,096.

Raven first checks `http://127.0.0.1:8081` for an active single-model server and uses it (leaving it running on exit) when available. Otherwise, Raven manages at most one Kapitsa server per workspace. To target a different running server, supply both options:

```sh
raven --endpoint http://127.0.0.1:8081/v1/chat/completions --model MODEL_ID
```

## Verification

```sh
python3 -B -m unittest discover -s tests
```
