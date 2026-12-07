# Raven

Raven is a minimal local terminal chat client. It runs Qwen3.5-4B through `llama-server` (`llama.cpp`) on macOS, Linux, and Windows using only the Python standard library at runtime.

## Quick Start

Requires Python 3.11 or later. From the repository root:

```sh
# macOS / Linux
python3 install.py
python3 run.py

# Windows
python install.py
python run.py
```

`install.py` detects your OS and CPU architecture, downloads the pinned `llama.cpp` release (`b13041`) into `bin/llama/`, downloads `Qwen3.5-4B-Q4_K_M.gguf` from [ggml-org/Qwen3.5-4B-GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) on Hugging Face into `models/`, and verifies SHA-256 checksums for both. Run `python3 install.py --dry-run` to inspect the resolved URLs and checksums before downloading, or `python3 install.py --run` to install and launch chat in one step.

Optional editable install (exposes the `raven` command):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

## Use

```sh
python3 run.py
python3 run.py "Explain what a language model is."
python3 run.py --max-tokens 1024 "Explain TCP/IP."
```

Terminal chat streams output and handles each prompt independently without conversation history, persistent memory, or external tools. Use `/help` to list commands and `/quit` or `/exit` to leave. Ctrl-C interrupts a response or exits at the prompt. Output defaults to 2,048 tokens and accepts limits from 1 to 4,096.

Raven first checks `http://127.0.0.1:8081` for an active single-model server and uses it (leaving it running on exit) when available. Otherwise, Raven manages at most one `llama-server` process per workspace using the single `.gguf` file in `models/`. To target a different running server, supply both options:

```sh
python3 run.py --endpoint http://127.0.0.1:8081/v1/chat/completions --model MODEL_ID
```

## Verification

```sh
python3 -B -m unittest discover -s tests
```
