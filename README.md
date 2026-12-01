# Raven

Raven is a lightweight local AI agent written in Python.

It uses local language models and tools to answer questions and perform supported tasks. Local inference runs through llama.cpp without requiring a cloud AI API.

## Purpose

Raven aims to become a general-purpose AI agent that runs on a user's own computer.

Its development focuses on practical usefulness, simplicity, computational efficiency, and reliable execution.

New capabilities are developed incrementally through experimentation and evaluation, with an emphasis on minimizing unnecessary software complexity.

## Features

- Local language model interaction.
- Automatic model server startup and shutdown.
- Interactive terminal interface.
- Controlled file access.
- Structured output validation.
- Deterministic computation.
- Persistent facts and checkpoint recovery for tool-free requests.
- Execution time, token, and tool limits.

A direct prompt requires one model call. File access, structured output, and persistent state require explicit grants or contracts.

## Requirements

- Python 3.11 or later.
- For model-backed requests, llama.cpp with the `llama-server` executable and a compatible GGUF model.

### Platform compatibility

| Platform | Status |
|---|---|
| macOS (Apple Silicon) | Tested |
| macOS (Intel) | Not tested |
| Ubuntu 24.04 (ARM64) | Tested in Colima |
| Other Linux environments | Not tested |
| Windows (WSL) | Not tested |
| Windows (native) | Not supported yet |

## Quickstart

### 1. Install llama.cpp

On macOS, llama.cpp can be installed using Homebrew:

```bash
brew install llama.cpp
```

Alternatively, obtain a compatible build from the [llama.cpp releases page](https://github.com/ggml-org/llama.cpp/releases).

On Linux, extract the archive for your architecture and keep the bundled libraries alongside `llama-server`. If the Ubuntu CPU build reports a missing `libgomp.so.1`, install it with:

```bash
sudo apt install libgomp1
```

Raven searches for `llama-server` in the following locations:

- The local `bin/` directory.
- The system PATH.
- `~/llama.cpp/build/bin/`.

### 2. Prepare a model

The reference model used during development is Qwen3.5-4B Q4_K_M.

Create the model directory from the repository root:

```bash
mkdir -p models
```

Place the GGUF file inside it:

```text
models/
└── Qwen3.5-4B-Q4_K_M.gguf
```

Model files must be obtained separately.

The `models/` and `bin/` directories are excluded from Git.

### 3. Run Raven

From the repository root:

```bash
python3 run.py
```

Raven automatically starts the model server and waits until the model is ready.

```text
Loading Qwen3.5-4B-Q4_K_M.gguf...
Ready. Enter a prompt or type /quit.
Raven>
```

Enter a question to begin. Type `/quit` to exit and stop the model server started by Raven.

Each prompt is currently an independent request. Conversation history is not automatically carried between prompts.

## Usage

### Single prompt

```bash
python3 run.py "Explain gravity in simple terms."
```

### Select a model

```bash
python3 run.py --gguf models/another-model.gguf
```

If multiple GGUF files are available in `models/`, specify which model to use.

### Specify a server executable

```bash
python3 run.py --server /path/to/llama-server
```

### Use an existing model server

The launcher chooses a temporary endpoint and model alias for each session.

For direct CLI usage and structured requests, start a compatible server from the repository root:

```bash
llama-server -m models/Qwen3.5-4B-Q4_K_M.gguf \
  --alias qwen3.5-4b --host 127.0.0.1 --port 8081 \
  --parallel 1 --ctx-size 8192 --jinja \
  --offline --no-context-shift --reasoning off \
  --cache-ram 0 --no-cache-prompt
```

Use the full path to `llama-server` if it is outside your PATH.

From a second terminal, run:

```bash
python3 -m raven "Hello"
```

The direct CLI uses the following defaults:

| Setting | Value |
|---|---|
| Endpoint | `http://127.0.0.1:8081/v1/chat/completions` |
| Model alias | `qwen3.5-4b` |

Use `--endpoint` and `--model` to specify a different configuration.

### Structured requests

Raven accepts explicit JSON requests for tasks requiring defined execution contracts.

Create a file named `request.json`:

```json
{
  "op": "ask",
  "prompt": "What is the capital of Japan?",
  "schema": {
    "type": "object",
    "properties": {
      "capital": {
        "type": "string"
      }
    },
    "required": ["capital"],
    "additionalProperties": false
  }
}
```

With a compatible model server running, execute:

```bash
python3 -m raven --request request.json
```

When validation succeeds, Raven returns the parsed object in `output` with `status` set to `structured`.

Raven also supports explicit requests for file operations, deterministic calculations, record selection, and persistent state.

Supported deterministic operations do not require a running model server.

## Architecture

```text
raven/
├── raven/
│   ├── __init__.py
│   ├── __main__.py
│   ├── contracts.py
│   ├── files.py
│   ├── model.py
│   ├── runtime.py
│   └── state.py
├── bin/
├── models/
├── tests/
├── run.py
├── pyproject.toml
├── .gitignore
└── README.md
```

| File | Responsibility |
|---|---|
| `run.py` | Model server lifecycle and interactive launcher |
| `__init__.py` | Package marker |
| `__main__.py` | Command-line interface |
| `contracts.py` | Validation and deterministic computation |
| `files.py` | File permissions and operations |
| `model.py` | Language model communication |
| `runtime.py` | Execution control |
| `state.py` | Persistent state and recovery |

Raven uses the Python standard library without external agent frameworks.

The launcher is separate from the core runtime, allowing Raven to operate independently of its interactive interface.

## Testing

The current implementation passed 31 offline tests on macOS (Apple Silicon) and Ubuntu 24.04 (ARM64) in Colima.

Live launcher testing with Qwen3.5-4B Q4_K_M confirmed model server startup, prompt execution, and shutdown on both tested configurations.

The initial core implementation also passed five live integration scenarios on macOS.

Run the offline tests:

```bash
python3 -B -m unittest discover -s tests
```

These results apply to the tested configurations.

## Status

Raven is in early development and currently supports a limited set of tools and execution mechanisms.

Future development will explore broader tool integration, persistent context, task execution, and background operation.

GitHub integration is the first planned expansion.

Structural validation does not guarantee semantic correctness. Capabilities are evaluated individually as they are developed.