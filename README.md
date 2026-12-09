# Raven

**Local intelligence. In your terminal.**

Raven is a minimal terminal assistant that runs a language model on your own computer. Ask questions, continue a conversation, and search the web when current information is needed. No cloud inference account or API key is required.

## Highlights

- Local GGUF inference through a managed llama.cpp server.
- A scrollback-native terminal interface with streaming Markdown.
- Optional web retrieval with source-link validation and visible warnings when evidence is unavailable or uncited.
- Switch between installed models and supported reasoning modes without restarting the application.
- Workspace-local installation with size- and checksum-verified runtime and starter model downloads.

## Quick start

Requires Git, Python 3.12 or newer with pip, and internet access for initial setup. A fresh installation downloads about 3.1 GB of model and runtime assets, plus Python dependencies. Allow additional disk space for extraction and local dependencies.

**macOS / Linux**

```sh
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 install.py
python3 run.py
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python install.py
python run.py
```

Linux and Windows installation paths are implemented but live qualification is pending.

## Usage

Start Raven interactively, or send a single prompt:

```sh
python3 run.py "Explain TCP/IP."
```

In an interactive session, try asking a follow-up question or requesting current public information. Web retrieval is model-directed and can fail; check any sources against the answer.

| Command | Action |
| --- | --- |
| `/help` | Show commands and keyboard shortcuts |
| `/model` | Select an installed model and reasoning mode |
| `/status` | View session and performance statistics |
| `/reset` | Start a fresh conversation |
| `/clear` | Clear the terminal without resetting context |
| `/copy` | Copy the last reply |
| `/quit` | Exit Raven |

Press Enter to send, or Esc / Ctrl+C to cancel an active turn. See the [reference](docs/reference.md) for multiline input and other controls.

## Models and hardware

| Model | Availability |
| --- | --- |
| Qwen3.5-4B Q4_K_M (Fast) | Starter model, approximately 2.8 GiB on disk; installed on a fresh setup |
| Qwen4-35B-A3B AD-IQ2-PLE4-Mixed-v1 | Optional manual installation; approximately 23.4 GB for both shards |
| Custom GGUF | Place compatible complete files in `models/` |

The installer uses llama.cpp b13041. The starter model is preferred when no selection is saved; existing saved selections remain in effect. Qwen4 is not downloaded automatically. See [model sources and licensing](THIRD_PARTY_NOTICES.md) and the [reference](docs/reference.md#model-management).

Disk size is not a RAM requirement. Live inference has been evaluated on an Apple M2 with 16 GB RAM; minimum hardware requirements and performance across other machines are not yet established.

## Platform status

| Platform | Verification |
| --- | --- |
| macOS Apple Silicon | Live local inference evaluated on M2, 16 GB; fresh-install and full TUI requalification pending |
| macOS Intel | Installer support; live qualification pending |
| Linux x86-64 / ARM64 | Installer support; live qualification pending |
| Windows x86-64 / ARM64 | CPU runtime installer support; live qualification pending |

## Privacy and limitations

Inference runs locally on loopback. Conversation context stays in memory and is discarded when Raven exits. Local settings and bounded performance measurements may persist on disk.

Web search sends search queries to external providers; page reading makes requests to external websites. Raven does not deliberately upload the full conversation or local files. Its query guard cannot detect every sensitive phrase. Avoid entering confidential information in requests that may trigger search.

Once installed, local inference does not require internet access. Web retrieval does. Use `/quit` or a normal interrupt to shut down; a force-killed parent can leave its inference process running on POSIX systems. Search providers can time out or return no results, and local models can misinterpret evidence or generate incorrect answers. A valid source link does not prove the answer is supported by that source.

## Documentation

- [User and technical reference](docs/reference.md)
- [Design principles](docs/design.md)
- [Third-party components and model sources](THIRD_PARTY_NOTICES.md)
- [Contributing](CONTRIBUTING.md)
- [Security reporting](SECURITY.md)

## License

Raven source code is licensed under the [MIT License](LICENSE). Models, runtimes and dependencies retain their own licenses.

*There is always a better way to understand.*
