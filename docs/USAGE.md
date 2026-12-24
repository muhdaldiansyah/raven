# Using Raven

The complete user guide: setup, every command, and the details behind each capability. For a first look, start with the [project README](../README.md).

- [Setup and maintenance](#setup-and-maintenance)
- [The terminal](#the-terminal)
- [Command reference](#command-reference)
- [Models and modes](#models-and-modes)
- [Workspace and files](#workspace-and-files)
- [Documents](#documents)
- [Data analysis and piped modes](#data-analysis-and-piped-modes)
- [Memory and history](#memory-and-history)
- [Teaching Raven](#teaching-raven)
- [Plans, tasks and reminders](#plans-tasks-and-reminders)
- [Web lookups](#web-lookups)
- [Voice](#voice)
- [Limits](#limits)

Peer-to-peer messaging has its own guide: [Networking](NETWORKING.md). Privacy and authorization rules are collected in [Security](SECURITY.md).

## Setup and maintenance

### First start

Use Python 3.12 or later. Install the same Raven revision in a private folder on each device. From Terminal on macOS or Linux, or PowerShell on Windows, run

```sh
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 run.py
```

Where Python is called `python`, as is common on Windows, use `python run.py`. If you already have the folder, just start Raven there. Raven opens offline with no model, graphics setup, Python packages or account.

- **Use AI** by typing a question if a model and runtime are installed. Raven opens the terminal and prepares the installed selection in the background. With nothing installed, enter `/model` to review the download or place your own GGUF in `models/` first.
- **Try peer messaging** (experimental and frozen) with `/online`. See [Networking](NETWORKING.md).
- **Get help** with `/help` and quit with `/exit`.

### What setup installs

Raven starts in Plain when the optional full terminal UI (`prompt_toolkit` 3.0.52) is missing. Both terminals use the same commands. `python3 run.py --setup` retains the full interactive setup for people who want the local AI, terminal and optional file tools together. Review the listed downloads before accepting.

| Action | What Raven may offer to install |
| --- | --- |
| `python3 run.py --setup` | What `/model` would install, plus the full terminal UI, Pyflakes and the document packages in `.raven/`. Running it again offers each optional package that is still missing; declining optional packages still starts Raven. |
| `/online` (alias: `/talk`) | Iroh 1.2.0 from PyPI into `.raven/`, using pip and pinned wheel hashes. An existing compatible installation or the previous `.raven/peers-env` can be reused without activation. |
| `/voice` | The [voice](#voice) speech models in `models/voice/` (2.4 GiB) and audio packages in `.raven/voice-env/`, on Apple Silicon only. |
| `/model` | Missing llama.cpp runtime, optional Apple Silicon optimization in `bin/llama-b13368/` and, if needed, the Default Qwen3.5-4B Q4_K_M in `models/` (about 3 GB). With the Default on Apple Silicon with macOS 14 or later, also the optional [Kapitsa](#kapitsa) runtime and its copy of the model (about 4.6 GB to download, 3.1 GB kept). A damaged Default may be offered for repair. |

An installation that already has the Default is asked once at start whether to add Kapitsa; `python3 run.py --setup` asks again. Raven checks sizes and pinned SHA-256 values on runtime and model downloads. Verified files replace staged copies atomically. Cancel with Ctrl+C or Esc in the full UI. A blocked download can take until the current read times out. Retry the command to resume a partial runtime or model download. A declined or failed setup leaves peer controls available. For missing pip, install it with your Python distribution. Raven never installs drivers, system packages or global Python packages.

A saved selection is kept. Fix missing or unreadable custom files in `models/` or choose another model with `/model`. Office and PDF tools load installed packages on demand. Missing Pyflakes checks report `NOT_RUN`. Pipes, `--csv`, `--csv-calc`, `--edit` and prompt arguments never ask or download. They report incomplete setup on stderr.

### Startup and background preparation

Ordinary interactive startup uses installed assets and keeps peer commands available during model preparation. Enter `/status` to see the preparation phase and, once finished, the model load and background prefill times. If you submit a prompt during loading, Raven reuses the launch and skips a prefill it has yet to start. When a matching full startup prefill is underway, Raven waits for it and requests reuse of its cache. After preparation, `/status` shows the elapsed time and the number of tokens processed when the server reports it. Quit to cancel preparation and release the model.

For some requests Raven holds the answer until it can check claims about actions. In the interactive terminal, `Drafting...` appears when the model starts writing a buffered reply. You can still press Esc to cancel. The status does not indicate that any action took place.

The footer shows total response time and decode speed when available. In ordinary chat, TTFT measures time from submission to first visible response text. Tool turns label the same interval “to reply (incl. tools)” because it can include generating the proposed action, waiting for approval, and running checks.

Use `python3 run.py --messaging-only` to skip automatic preparation for one session. Human messaging works with no inference server. A local prompt, model selection, or explicitly authorized remote AI request can still load an installed model on demand.

### Maintenance installer

Normal use needs only `python3 run.py`. The internal installer is for exceptional maintenance and the optional DFlash draft. Stop Raven first, then run it from the Raven folder.

```sh
python3 -m raven.setup.installer --dflash
```

- `--dry-run` shows the resolved downloads, checksums, and installation paths without writing files.
- `--force` reinstalls the pinned runtime and refreshes the installed Default weights, for example after a SHA-256 mismatch.
- `--dflash` installs the 381 MB llama.cpp draft and keeps the 1.27 GB draft bundled with Kapitsa on supported Macs. Use `--dflash --no-kapitsa` for llama.cpp alone. See [DFlash](#dflash).
- `--no-kapitsa` skips [Kapitsa](#kapitsa) when the installer sets up the Default on Apple Silicon.
- `--run` launches Raven after setup.

Without options it verifies the pinned runtimes and the Default by SHA-256, downloads the Default (about 3 GB) when no eligible local model is present, and installs the terminal UI, Pyflakes and the document packages in `.raven/`.

## The terminal

Start `python3 run.py` for interactive chat. Offline startup uses a minimal personal assistant presentation (`❯ Type a message...`, shaded user messages, and `◆` Raven responses). Entering `/online` switches automatically to the unified communication presentation (`To Raven ❯ Type a message...` or `To <friend> ❯ Type a message...` with explicit sender labels), and `/offline` returns to the offline presentation without altering conversation history.

Type `/` for commands. For a stateless reply, pass a prompt as an argument, as in `python3 run.py "Explain TCP/IP."`.

| Key (full terminal UI) | Action |
| --- | --- |
| Enter | Send the message or run the selected command |
| Up / Down | On an empty prompt while online, switch between Raven and approved friends; otherwise move the cursor or navigate a menu |
| Ctrl+P / Ctrl+N | Recall previous or next input (also Alt+Up / Alt+Down) |
| Ctrl+J | Insert a newline (also Alt+Enter, or a trailing `\` then Enter) |
| Esc | Cancel the active turn or close a menu |
| Ctrl+C | Cancel the turn, clear the draft, or exit when the prompt is empty |
| Ctrl+L | Clear the screen |

In Plain, Ctrl+C cancels a response or exits at the prompt, and `/online` and `/leave` replace Up/Down for switching recipients.

## Command reference

### Command-line options

| Option | Effect |
| --- | --- |
| `python3 run.py` | Interactive chat |
| `python3 run.py "PROMPT"` | One stateless reply, then exit |
| `--workspace DIR` | Set the working directory and grant standing reads |
| `--setup` | Offer full local AI and terminal setup before chat |
| `--messaging-only` | Open chat without preparing local AI at startup |
| `--csv` | Answer a question about UTF-8 CSV from stdin and print JSON |
| `--csv-calc` | Like `--csv`, but require a calculation between columns, two grouping keys or a group filter |
| `--edit` | Revise UTF-8 text from stdin and print the complete result |
| `--max-tokens N` | Output ceiling for every model step, including tool calls, 1–4,096 (default 4,096 for Qwen3.5-4B Reasoning and 2,048 otherwise) |

`--workspace`, `--setup`, `--messaging-only`, `--csv`, `--csv-calc` and `--edit` are mutually exclusive.

### Session

| Command | Effect |
| --- | --- |
| `/help` | Commands and keyboard shortcuts |
| `/status` | Active model, context, limits, active tools, preparation progress and session statistics |
| `/model` (alias `/models`) | Select a local model, runtime and mode; install the runtime or the recommended model if missing |
| `/runtime` | Switch the recommended Qwen3.5-4B between Kapitsa and llama.cpp without changing model or mode |
| `/voice` | Turn [speaking and spoken replies](#voice) on or off (Apple Silicon) |
| `/listen` | Keep talking. Raven answers aloud, then listens again |
| `/duplex` | Talk at any time, also over Raven's answer (full-screen terminal) |
| `/clear` | Clear the screen and keep the conversation |
| `/reset` | Start a new conversation |
| `/copy` | Copy the last response to the clipboard (full UI) |
| `/exit` (alias `/quit`) | Close Raven |

### Tools and lookups

| Command | Effect |
| --- | --- |
| `/workspace` | Show the active tools and workspace scope |
| `/workspace DIR` | Set the working directory and grant standing reads |
| `/workspace off` | Revoke standing reads and return to the launch directory without clearing history |
| `/recipe save NAME` | After an answer Raven verified with read-only steps (no failed operation), keep those steps. Saved only if replaying them gives the same results. RAM only |
| `/recipe NAME VALUES` | Rerun a recipe with the request's numbers and file names replaced, in order. Each step is validated and checked again; no model call. `/recipe` lists recipes |
| `/web auto QUESTION` | Plan up to three public searches with one approval |
| `/web QUESTION` | Search for a public excerpt, with approval |
| `/web pypi:PACKAGE`, `/web github:OWNER/REPO` | Look up the latest release, with approval |

### Memory, history and learning

| Command | Effect |
| --- | --- |
| `/memory on`, `/memory project`, `/memory off` | Open the personal or project scope, or close memory |
| `open my memory`, `close my memory` | Same as `/memory on` and `/memory off` |
| `Raven, REQUEST` | With memory open, draft a private request for review |
| `confirm draft`, `discard draft` | Same as `/accept` and `/discard` |
| `/memory list [OFFSET]`, `/memory history [OFFSET]` | Current records, or all revisions |
| `/memory backup`, `/memory restore FILE`, `/memory approve` | Export, restore and approve restored records |
| `/name NAME`, `/style TEXT` | Save a name and a response style that accompany requests while memory is open |
| `/remember TOPIC = DETAIL` | Save a fact |
| `/prefer TOPIC = PREFERENCE` | Save a preference |
| `/know TOPIC = VALUE \| SOURCE \| YYYY-MM-DD` | Save sourced knowledge with a review date |
| `/claim TOPIC = TEXT` | Save an unverified note, excluded from recall |
| `/recall WORDS` | Search records, up to three results |
| `/correct NUMBER TEXT`, `/forget NUMBER` | Revise or erase a record |
| `/history on`, `/history off`, `/history list`, `/history resume N` | Record, stop, list or resume completed exchanges |
| `/learn TOPIC = APPROACH` | Save your own correction for future requests |
| `/teach`, `/test`, `/promote`, `/apply`, `/revise`, `/retire`, `/rollback` | Skills, see [Teaching Raven](#teaching-raven) |
| `/plan GOAL`, `/accept`, `/discard` | Draft a checklist and accept or dismiss a draft |
| `/goal`, `/tasks`, `/task`, `/initiative`, `/delegate` | Goals, see [Plans, tasks and reminders](#plans-tasks-and-reminders) |

### Peers

| Command | Effect |
| --- | --- |
| `/online` (alias `/talk`) | Go online on your LAN or the internet, and select friends |
| `/friends` | Manage friends, pending requests and AI permissions |
| `/offline` | Disable peer networking |
| `/invite`, `/add INVITATION` | Pair with a friend on another network |
| `/online IP` | Manual pairing and adapter binding when discovery is blocked |
| `/leave` | Return to personal Raven (Plain) |
| `@raven QUESTION`, `@ravens QUESTION` | Ask a friend's Raven, or have your Raven ask it |

## Models and modes

Use `/model` to choose from **Recommended**, the Qwen3.5-4B Q4_K_M starter verified on the reference Mac, or **Installed**, every complete GGUF in `models/` listed by file name. Earlier versions grouped models as Default, Advanced and Custom; saved selections are stored by file name and keep working. Place compatible GGUF files in `models/`. Keep every shard of a split model together and select it by its first shard. Raven verifies the Default model by size and SHA-256. User-supplied models get basic file and header checks, so source them from a trusted provider. Raven tells you when it does not know a model's [chat template](SECURITY.md#downloads).

Choose a mode for what you want to do. Each mode is a fixed combination of existing settings; Raven does not classify your requests or run extra inference to pick one.

| Mode | Settings | Use |
| --- | --- | --- |
| **General** (default except Ora) | Reasoning off | Fast everyday conversation and general tasks |
| **Coding** | Reasoning off + [DFlash](#dflash) | Code and structured output. A faster decoding method for the same model, not a different model or better coding accuracy |
| **Reasoning** | Reasoning on | Complex reasoning and problem solving; slower |
| **Automatic** | Reasoning auto | The model's own default reasoning behavior, from its chat template |

Press Left/Right to change the mode (the Plain terminal asks). `/model` offers only the modes the selected model and runtime can start: Coding needs the Default on Apple Silicon and the draft for that runtime, Reasoning is hidden when the loaded model reports no thinking support, and Kapitsa does not run Automatic. Raven uses explicit runtime metadata to report thinking support and labels missing capability information as unverified. Raven keeps valid saved selections in `.raven/config.json`; the mode is not stored separately, so earlier selections open as the matching mode. With no valid selection, it prefers the recommended Default and otherwise picks the first complete other model in deterministic order. The large Qwen4-35B-A3B Ora 2.6bpw model (`qwen4exp` profile) requires explicit selection and is never downloaded automatically.

The Default uses 32,768 context tokens. Most custom models use 8,192. The optional M2 Ora profile uses 4,096. Which llama.cpp build each model uses is described in [Architecture](ARCHITECTURE.md#inference-runtime).

Raven stops the old server before a model switch and saves the choice after readiness and identity checks. A failed or cancelled switch tries to restore the prior model. If a selected model fails to load, use `/model` to choose an alternative. Full setup can offer Default for that session.

### Qwen3.5-4B Reasoning

Select **Reasoning** in `/model` for a 4,096-token ceiling including thinking. Use `/runtime` to choose the engine and `/status` to check the selection. An explicit `--max-tokens` still takes precedence. Switching modes updates the default without restarting Raven.

Raven asks llama.cpp to stop thinking with one quarter of the budget left (at most 384 tokens). For regular Kapitsa chat with a limit of at least 256 tokens, Raven sets aside the same amount for one direct attempt if the model runs out of thinking space or repeats an identical passage three times before answering. This attempt uses the original prompt with thinking off, shares the deadline and cannot call tools. Raven shows a notice. Verify important results, since a direct attempt may be less accurate. No automatic runtime or model change occurs.

### Qwen4 Ora on M2

Place both Qwen4-35B-A3B Ora 2.6 bpw shards in `models/`. In `python3 run.py`, open `/model`, choose **Installed**, select the first Ora shard and confirm **Reasoning** (the Ora default). Raven requests low effort per chat turn and leaves thinking off for structured tasks such as CSV queries. At the default 2,048-token output limit, Raven requests up to 1,664 thinking tokens to leave room for the answer. Choose **General** for faster replies or **Automatic** for the template default. Saved modes take precedence. Qwen4 always uses llama.cpp. Use `/status` to check for `llama.cpp b13368`, `20 CPU / 20 Metal, filtered prefetch` and context `4096`. Selecting the recommended model again returns to its usual settings.

This optional profile targets the 16 GB Apple M2 with the [local startup filter](ARCHITECTURE.md#ora-startup-filter) installed. Raven checks normal memory pressure, verifies both shards and runs one local server. Initial verification reads about 23 GB and can take several seconds. The filter skips one large startup read hint. Metal still uses substantial wired memory. While you type, Raven prepares the shared chat history in RAM. The first reply can take longer if you send a message as soon as the model loads. Later turns can reuse matching prefixes. Other hosts and installations without the filter keep the 8,192-token CPU profile.

With the [direct prefill library](ARCHITECTURE.md#ora-direct-prefill) installed, Raven automatically copies selected expert weights directly into shared Metal memory for eligible prompt batches. This can shorten preparation and time to the first token. Protected replies may still wait for checks before text appears. `/status` shows `direct prefill loaded` when the verified library is present in the server. To use the original transfer path for one session, run `RAVEN_ORA_PREFILL=0 python3 run.py`. This keeps the same model, 20/20 split, startup filter and full verification.

Raven normally prepares the full chat prefix while you type. To try a shorter background prefill for one launch, run `RAVEN_ORA_WARMUP=64 python3 run.py`. This prepares up to 64 tokens of the rendered prefix for an empty Ora conversation without required tools. Sending a message interrupts this optional prefill. The current inference batch may still need to finish. The actual request retains all instructions, and later turns use normal conversation preparation. A shorter prefill can increase time to first text if the server has fewer cached tokens available. Run `python3 run.py` without the variable to restore the default.

### Kapitsa

On Apple Silicon (M1 or later) with macOS 14 or later, the Default runs on [Kapitsa](https://github.com/nace-ai/kapitsa) 0.2.45 once setup has installed it. It uses Qwen3.5-4B in MLX 4-bit with multi-token prediction (MTP) for General and Reasoning. Automatic, other models and other hosts use llama.cpp. Kapitsa's files are in `bin/kapitsa-0.2.45/`, `models/kapitsa/` and `.raven/kapitsa/`. See [Benchmarks](BENCHMARKS.md#kapitsa) for measurements and limits.

Use `/runtime` to open the runtime menu or enter `/runtime kapitsa`, `/runtime llama.cpp` or `/runtime auto` directly. This works only for the recommended Qwen3.5-4B. If the mode is incompatible, choose a supported mode in `/model` first. Check the running engine with `/status`.

Where Kapitsa is installed, `/model` shows a runtime for the Default; press Tab to change it (the Plain terminal asks):

- **Auto** (default) prefers Kapitsa MTP for General and Reasoning and Kapitsa DFlash tree for Coding. It uses llama.cpp when Kapitsa is unavailable or fails to start. Automatic follows the model's reasoning default and always uses llama.cpp.
- **Kapitsa** never falls back: if it cannot start, Raven says why and keeps the previous model. Selecting it switches Automatic to General.
- **llama.cpp** runs the GGUF weights.

The choice is saved with the model in `.raven/config.json`; a configuration without it uses Auto. `/status` shows the runtime that actually serves, the mode, its checkpoint (MLX 4-bit or the GGUF file), its decoding (MTP depth 4, DFlash or conventional) and the reasoning setting.

### DFlash

For code and structured output, install the drafts with the [maintenance installer](#maintenance-installer). In `/model`, choose the Default model and the **Coding** mode. Reasoning stays off.

- **Auto** offers Coding if either runtime and its draft pass verification. It tries [Kapitsa DFlash tree](BENCHMARKS.md#coding-runtime-comparison) first, then llama.cpp DFlash. Either draft works on its own. If neither can start, Raven reports the fallback to General and keeps the Coding preference.
- **Kapitsa** requires its own verified MLX draft. A missing or damaged draft stops the switch.
- **llama.cpp** requires the optimized build and GGUF draft for Coding. If DFlash fails, it stays on llama.cpp with conventional decoding. See the [llama.cpp warning](ARCHITECTURE.md#inference-runtime).

## Workspace and files

Start `python3 ~/raven/run.py` from your project directory. With a tool-capable model, try these requests in one conversation.

> What does gross revenue mean?
>
> Read brief.txt. Which CSV does it mention?
>
> In that CSV, total quantity times price by region. Highest total first.
>
> Which region led?
>
> Update the heading in report.md to name that region.

Give Raven an absolute path or a path relative to its working directory. For example, ask “Read /Users/me/Documents/brief.pdf” or “Summarize ../notes.txt”. By default each file operation asks for approval. The calculator needs no grant. Use `/status` to check tools and scope. For repeated reads, `/workspace DIR` grants standing reads in that folder. `/workspace off` revokes them. The old `/chat` command remains an alias. File content stays in the conversation until `/reset`. Redirected sessions stay tool-free by default. See [Security](SECURITY.md#workspace-authorization).

Check the root, path, scope, operation, and proposed values. Press `y` to approve or `n` to decline in the full terminal UI. Each approval grants one file operation. Listing and searching can recurse. Declining ends tool use for that turn, and earlier approved changes still apply. For CSV results, check the proposed calculation and matched row count. The decimal calculator uses 2–12 operands with addition, subtraction, and multiplication: unsigned plain numbers from the current message and result IDs such as `E1`.

A model may support conversation without supporting structured tool calls. Some custom GGUF templates show the tools to the model, but llama.cpp cannot parse the calls. Raven reads those calls from the reply text and runs them through the same validation and approvals. On the reference Mac, SmolLM3 3B used `read_file`, `calculate` and `edit_file` this way. Granite 3.3 2B rarely chose a tool under Raven's instructions. If the template does not show tools at all, as with SmolLM2 1.7B, Raven blocks workspace requests before generation. Use `/workspace off` to keep talking or `/model` to choose a compatible model. For a one-shot prompt, omit `--workspace` for chat.

The available tools are `list_files`, `search_files`, `read_file`, `write_file`, `edit_file`, `delete_file`, `run_command`, `query_csv` and `calculate`.

### Action validation and self-correction

Before a workspace file read, Raven checks for explicit prohibitions, clear target mismatches in direct read requests, and commands originating in quoted or untrusted data. Naming one file as part of a broader investigation still allows Raven to propose other relevant reads. These checks cover simple English and Indonesian requests.

If a proposal conflicts with the request, Raven gives the model the rejected target and reason. It can revise the read up to twice per turn or answer directly. A repeated rejected target ends correction. Missing or ambiguous targets prompt a question. Every revision goes through validation and the existing workspace grant or approval policy. Declining approval ends the turn without retrying.

For single-file Python requests with an explicit ban on all libraries, Raven checks proposed source for imports before asking to write it. The static check also declines dynamic code through `exec` or `eval`. A successful write confirms the file was saved. An actual execution record is needed to confirm a run.

Operation lines come from Raven's own record, not from the model. `✓` means the operation ran, `▲` that it was denied or rejected before running, and `✗` that it failed. A check mark does not mean the answer is right. After the answer, a separate line gives Raven's report on the whole request: amber for unverified, red for incomplete, green for passed project checks. In a color terminal, result IDs are cyan and computed values bold. `NO_COLOR`, `TERM=dumb` and pipes get the same layout without color. Without UTF-8, the marks are `+`, `!` and `x`.

The execution report is separate from the model’s answer. A failed required operation or an unresolved verification can leave the task incomplete even after another tool succeeds. If a proposed calculation cannot use the current request or read-only results are mixed, Raven can show **Task completion unverified**. Review the operation lines and any errors. A one-shot workspace prompt exits with status 1 for either incomplete or unverified work. A validated operation does not prove the model chose the intended operation or interpreted the result correctly.

### Checking changes

Raven checks exact matches and file freshness before publishing a change, checks Python syntax and names after an edit, and reports observed edits, check results and unresolved verification separately from the model's explanation. A project can also declare its own test command in `.raven-verify.json`, which Raven runs with separate approval. The rules and the file format are in [Architecture: Verification](ARCHITECTURE.md#verification).

## Documents

Name the file and the change in ordinary chat. Raven uses the extension to choose the format. No Office application or online converter is required.

> Create stock.xlsx with columns Item and Quantity and two rows, Pen with 12 and Pad with 8.
>
> In stock.xlsx change the quantity in B3 from 8 to 17.
>
> Read minutes.docx and replace “Due Friday” with “Due Monday”.
>
> Create review.pptx with two slides. Title the first “Launch” with body “May” and the second “Owner” with body “Aisha”.
>
> Append a new page to report.pdf containing only “Review complete”.
>
> Delete the file draft.md.

| Format | Read and create | Edit |
|---|---|---|
| TXT, Markdown | UTF-8 text, including literal Markdown | Replace a unique exact span. Whole-file writes require an explicit overwrite proposal for an existing file. |
| CSV | Literal UTF-8 CSV. For calculations see the CSV limits below. | Replace exact text, including quoting and delimiters. Include the row when a value repeats. Check quoting yourself. |
| Word (.docx) | Read body and table paragraphs. Create one paragraph per nonblank line. | Replace a unique phrase within one text run. A phrase crossing formatting boundaries may require a shorter match. |
| Excel (.xlsx) | Read populated cells as `Sheet1!B2=8`. Create one sheet from CSV rows. Plain numbers of up to 15 digits become numeric cells. Leading-zero codes, URLs and formula-like input stay text. | Replace one existing plain text or numeric cell with the same type. Identify it by its full displayed entry or a unique value. Formula cells are read-only. Values are raw, so dates can appear as serial numbers. Raven does not recalculate formulas or refresh cached results. |
| PowerPoint (.pptx) | Read slide text in presentation order. For new slides, the first line is the title and the rest are body lines. Separate slides with a blank line or `---` on its own line. | Replace a unique phrase within one text run. Speaker notes and master slides are outside the edit scope. |
| PDF | Extract available text with physical PDF page numbers. Create plain, wrapped pages using Western European Windows-1252 text. Scans need a separate OCR step. | Append new text pages only. The approval shows an empty `old_text` and the proposed page text. No in-place replacement, redaction, or form editing. |

Read a file before editing. Raven checks the file fingerprint again before publishing. It reopens Office and PDF candidates in memory and compares the extracted content before saving. Office edits replace one XML part and copy the other parts intact. PDF appends retain the original bytes and check the original page text. Existing Office documents and PDFs cannot be overwritten with `write_file`. Use a new filename for a fresh document. Inspect important results in a viewer, particularly line wrapping and slide overflow. Complex layouts, protected or signed documents, embedded objects and images are outside the supported editing scope.

**Deletion is permanent.** `delete_file` asks for destructive approval for one regular file, even with standing workspace reads. It never recurses or moves the file to Trash. Check the path carefully. No prior read is required. If a previously read file changed, read it again before deleting. Deletion does not run project checks.

Native text reads allow 128 KiB and writes allow 256 KiB. Office and PDF files allow 4 MiB each, up to 256 KiB of input text and about one million extracted characters. Office archives allow 2,048 entries and 24 MiB expanded. Other limits include 50,000 Office text entries or cells, 5,000 new Word paragraphs, 100 new slides with up to 50 lines each, and 100 PDF pages. Reads default to the first 200 lines with a 12 KiB tool response limit. Ask for a specific line range to see more. File search scans text files. Use a named document read for Office or PDF content.

**Continuing a PDF read.** Page 1 is the first page in the file, including a cover. Printed page numbers can differ. The read reports the actual lines returned. Labels do not count as lines. When more text is available in the requested range, Raven can call `read_file` with just the same `path` and the returned `cursor`. This also resumes inside a line that exceeds the byte limit. The cursor stops at the requested `end_line` when supplied and at the end of the file otherwise. A cursor expires if the file changes, another PDF replaces the cached extraction, or you reset the session. Start a fresh read in that case.

**Reading order.** Some PDFs place words like `MUST NOT` separately from the sentence they qualify. Raven flags a page when it detects isolated English rule words. Check the rendered page before relying on a requirement or prohibition. This warning cannot catch every extraction error. A page with no extractable text can still contain important information.

## Data analysis and piped modes

Ask about a CSV file or a calculation using numbers in your message. The model proposes the operation and Python evaluates the validated expression on the local data, using decimal arithmetic. Raven shows the operation it ran and the number of rows it matched.

Each exact number a query or calculation returns gets a result ID, shown under its operation line. A later calculation can use the ID instead of a copied number, in the same request or a later one, so you can combine totals from several files or apply a rate you type:

```text
❯ Multiply the combined total amount of jan.csv and feb.csv by 0.0725.
  ✓ query_csv  jan.csv · SELECT SUM(amount) FROM data · 6/6 rows before grouping
               E1 = 18437.29
  ✓ query_csv  feb.csv · SELECT SUM(amount) FROM data · 6/6 rows before grouping
               E2 = 27619.84
  ✓ calculate  E1 + E2 = 18437.29 + 27619.84
               E3 = 46057.13
  ✓ calculate  E3 * 0.0725 = 46057.13 * 0.0725
               E4 = 3339.141925
```

The calculator can also do both steps in one call with `(E1 + E2) * 0.0725`. Parentheses can group any part, at any depth, such as `E1 / (E1 + E2) * 100` for a share. Each parenthesized intermediate and the final result get an ID. Numbers still come from your request (once each) or from result IDs, and the whole calculation has a 12-operand limit.

Raven substitutes each ID with its recorded value and prints the values it used. A copied number that you did not type is still rejected. Before using a result from a file, Raven compares the file's identity and change times with the version it measured, without reading it again. If the file changed, it asks for a new query. Raven keeps the 24 most recent results until `/reset`. Every number you type must be used by some checked operation in the request. Otherwise Raven reports it, because it may be a dropped filter or limit, and marks the task completion unverified.

When a turn produces exact results, Raven checks decimal figures in the draft answer before displaying it. It accepts current results, including intermediate steps, and allows input numbers alongside them. A mismatch can trigger one correction in the same turn. If the figures still lack support, Raven withholds the draft and marks completion unverified. This check cannot tell whether the model chose the right calculation or assigned a value to the right group.

The pipe modes read UTF-8 from stdin, write the complete validated result to stdout, and report diagnostics on stderr.

```sh
printf 'region,grams
Lab,0.1
Lab,0.2
Home,3.7
' | python3 run.py --csv "Total grams by region."
printf 'This is a smal test.
' | python3 run.py --edit "Fix the typo."
```

- `--csv` sends the question and schema to the model. Python applies the checked filters, aggregates, and ordering. JSON preserves decimals as strings and counts as integers. CSV input is limited to 4 MiB, 100,000 rows, 500,000 cells, and 32 columns, with up to 1,000 returned records. Conversational queries share those limits and cap tool output at 12 KiB.
- `--csv-calc` requires a two-column calculation inside an aggregate, grouping by two fields, or filtering groups by an aggregate. Two-column calculations support addition, subtraction, and multiplication. Conversational CSV work can combine these with basic views. Division, nested arithmetic, and OR filters are unsupported.
- `--edit` applies up to 16 exact, unique, non-overlapping replacements and preserves bytes outside those spans in piped output. To save it, redirect to a separate destination so the shell cannot truncate the source.

All three modes accept a request of up to 4,096 UTF-8 bytes. `--max-tokens` limits the model's interpretation, with caps of 128 tokens for CSV and 512 for edits.

## Memory and history

Memory and recording start off every time. In an interactive terminal, use `/memory on` for a personal profile or `/memory project` for the launch directory. Standing workspace grants and private recall are mutually exclusive. Check `/status` and `/memory` for controls. Records are stored as plaintext on your computer; read [Security: Local data](SECURITY.md#local-data) before saving anything sensitive.

For ordinary requests you can start with `open my memory`. With memory open, the address `Raven, ` starts a private draft. Give one self-contained request on a single line. Review the exact operation, subject, value and any numbers. Type `confirm draft` immediately to proceed or `discard draft` to dismiss it. A new request dismisses the old draft. Even lookups require confirmation.

```text
open my memory
Raven, please store the fact that Linden gate is South
confirm draft
Raven, can you look up the saved Linden gate?
confirm draft
close my memory
```

Try `Raven, list my current tasks`, `Raven, make a plan for a small art fair this autumn`, `Raven, in 12 minutes please remind me to collect the keys` or `Raven, turn on reminders for me`. Saving a reminder leaves session settings unchanged. Supply delays as a number of minutes and use the latest record number for task and skill changes. After a tool call try `Raven, review the outcome of your last tool call` or `Raven, learn this correction for totals: check the units`.

Drafting uses the active local model without tools, memory lookup or conversation history. Drafts stay out of chat history. They can misunderstand quotes, uncertainty, recipes and timing. Discard incorrect drafts. A confirmed checklist records manual steps. File actions, unattended delegation, backup, deletion and history recording each have separate controls. Use ordinary chat without the address for questions or work. For exact control you can also use the commands below.

```text
/memory on
/name Raven
/style Prefer short numbered lists in weekly summaries.
/remember workshop = Tuesday at 10
/prefer invoices = Round totals to two decimal places.
/know office = North wing | move notice | 2027-01-31
/recall workshop
/memory list
```

Use a current review date with `/know`. After that date the record remains available for inspection and drops out of automatic recall. Use `/claim topic = text` for an unverified note excluded from recall. For precise retrieval put the subject first and the attribute next, as in `/remember Linden gate = South`. Raven can include your chosen name and style, one matching record and one applicable tested skill in an ordinary request. Reference numbers appear in the terminal. Automatic matching checks words in the topic and can abstain on ties. It can miss paraphrases or confuse related fields. Use `/recall words` to search more broadly, including values, for up to three results. A saved preference does not authorize any tool.

- `/history on` stores future completed exchanges in this scope, including approved file results and verification details. Use `/history off` to stop. `/history list` shows the most recent entries. After restarting, enable the same scope and use `/history resume 3` to load the last three into an empty chat. You can resume up to 50 at a time. Earlier conversations may contain obsolete information.
- Check `/memory list` for current record numbers and `/memory history` for revisions. Each update returns a new number. Use `/reset` to clear active chat before changing scope, correcting or forgetting a record. `/correct 3 Wednesday at 11` revises record 3. A knowledge correction needs the source and review date again. `/forget 3` erases that record and its revision chain. Independently saved exchanges, terminal scrollback and previous backups keep their copies. `/memory off` disables recall and scheduling.
- `/memory backup` exports all scopes, revisions and recorded exchanges. To recover, put your own backup with its original filename and private permissions in the new empty profile. Use `/memory restore backup-….json` with the actual filename. Its checksum detects corruption and cannot establish authorship. Inspect `/memory list` before `/memory approve` in each restored scope. Imported tasks and skills remain inactive. Recreate commitments explicitly and use `/revise` and fresh tests for skills. Projects use absolute paths. Restoring a backup stops recording and scheduling.
- Storage stops at 10,000 records including revisions, 500 recorded exchanges or 4 MiB of conversations, with a 64 KiB limit per encoded exchange. A failed journal write stops recording and leaves the completed exchange in RAM. No automatic deletion.

The storage format is described in [Architecture: Owner data format](ARCHITECTURE.md#owner-data-format).

## Teaching Raven

With memory open, save your own correction for future requests with `/learn topic = corrected approach`, review it with `/recall topic` and revise it with `/correct NUMBER corrected approach`. Only corrections you write enter future requests. Model weights stay fixed.

Try `/teach To make a ticket code, uppercase the part before the slash and add REF- at the front.` Review the proposed recipe and immediately use `/accept` or `/discard`. You can also write the steps directly. In an empty profile the sequence below uses each new record number returned by Raven.

```text
/teach ticket code = take text before / then uppercase then prefix REF-
/test 1 ab/17 => REF-AB
/test 2 df/42 => REF-DF
/promote 3
/apply 4 wx/92
```

With memory open you can also ask `Raven, teach a ticket code by making the text uppercase`, `Raven, test skill 1 with elm expecting ELM` or `Raven, please promote skill 3`. Review each draft and use the number from the latest receipt. Test two distinct examples with expected outputs before promotion. Check any proposed delimiters carefully.

A skill acts on one short line of text. Available steps are `uppercase`, `lowercase`, `title case`, `collapse spaces`, `prefix X`, `suffix X`, `take text before X` and `take text after X`. Join up to six with ` then `. To change a skill use `/revise NUMBER steps`, `/retire NUMBER` or `/rollback CURRENT EARLIER`. Reset first if the conversation used it. Direct application is deterministic. In chat the model can still misinterpret a reference.

## Plans, tasks and reminders

Use `/plan Prepare a book exchange for Saturday`, review the proposed checklist, then `/accept` or `/discard`. Alternatively, enter `/goal Book exchange | Confirm venue | Invite guests | Check attendance`. Inspect `/tasks` for current numbers and results. Use `/task NUMBER next` after completing each step. Other actions include `done`, `pause`, `resume`, `cancel`, `after OTHER_NUMBER`, `due 15m` and `by YYYY-MM-DD HH:MM` for expiry in local time. The `event` trigger waits for a completed turn containing only successful native reads, CSV operations or arithmetic.

Timers run while the terminal is open. Re-enable your memory scope and choose an initiative mode each session. The default `/initiative reactive` stops timers. `suggestive` sends reminders. `supervised` proposes tasks that you can confirm with `/task NUMBER run`. Only `delegated` can run a bound skill unattended. Bind one task without checklist steps using `/delegate TASK_NUMBER SKILL_NUMBER literal input`. This saves the result in the task and requires the same active skill version. Initiative cannot run file tools, shell commands, web lookups or inference.

Allow at least five seconds of idle time. Defaults include quiet hours from 22 to 07, a 15-minute interval between notices and AC power only on macOS. Unknown power blocks automatic execution. Change these with `/initiative quiet 22 7`, `/initiative quiet off`, `/initiative interval 5` or `/initiative power any`. Use the full terminal UI for reminders. The plain terminal can wake while waiting for input on POSIX. Sleeping or closing the computer can delay checks.

## Web lookups

`/web` is experimental. In the interactive terminal, type a self-contained question after `/web`. Review the destination and the public text or identifier before approving each request. Decline with `n`. Ordinary chat stays offline.

```text
/web auto How long did the first Ingenuity flight last according to NASA?
/web Which version of Python made dictionary insertion order a language guarantee?
/web pypi:prompt_toolkit
/web github:ggml-org/llama.cpp
```

With `/web auto`, the selected local model proposes two alternative searches. Raven adds the original terms as a fallback. Inspect the public question and terms before pressing y once. The plan cannot change after approval. Raven checks up to two excerpts per search, retains up to four recent excerpts for comparison, and stops on a supported selection. It shows one or two matched passages with their source links. It does not generate a free-form summary. Missing or unmatched evidence advances to the next query. A transport error stops the run. Text matches alone cannot establish that a claim is true. The command works without a workspace, Codex or Claude.

For a release, use the last two forms. Raven reads the [PyPI project version](https://docs.pypi.org/api/json/) or [GitHub's latest full release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) directly and links to the record. GitHub prereleases and nightly tags can differ. These lookups use no model generation.

For questions, [Parallel's anonymous search service](https://parallel.ai/mcp) receives the question and derived search terms. The selected local model proposes a short phrase from up to two search results. Raven checks for that phrase only in the result selected by the model and displays the surrounding excerpt and its link. Without a match it can show unverified leads. The time shown is the lookup time. **Check the source before relying on the excerpt.** An index can lag, a passage may contradict a question, and complex questions may need more evidence or calculation. Raven does not open returned links or claim independent verification.

Web results stay out of the model's conversation history and workspace tools. Use `/copy` in the full UI to keep a result. Esc cancels work in progress but cannot recall a request already sent. Each query uses one bounded HTTPS request. The ordinary form makes one query. Auto sends only queries from the approved plan. No redirects or fallback providers. Rate limits and outages can prevent an answer. What a lookup discloses is described in [Security: Web lookups](SECURITY.md#web-lookups). A small reliability study is summarized in [Benchmarks](BENCHMARKS.md#web-lookups).

## Voice

Experimental and off until you enter `/voice`, `/listen` or `/duplex` in an ordinary `python3 run.py` session. It needs Apple Silicon, macOS 15 or later, and Python 3.12, 3.13 or 3.14 for the audio packages. Raven itself can run on a newer Python.

The first of these lists the downloads and asks. Speech models go to `models/voice/` and audio packages to `.raven/voice-env/`, all inside the Raven folder and checked against pinned hashes. Delete both folders to remove voice. macOS asks once whether your terminal may use the microphone.

With `/voice` you press Enter for each thing you say. `/listen` keeps the conversation going: speak, Raven answers aloud, then it listens again. `/listen` also turns voice on.

| Input while voice is on | Effect |
| --- | --- |
| Enter on an empty line | Listen until you pause, send what was heard, and speak the answer. |
| A typed message or command | Works as usual. Replies are read aloud too |
| Esc (full UI) or Ctrl+C | Stop listening, the reply or the speech, and leave `/listen`. Enter it again to continue |
| `/voice` | Turn voice off and close its process |

Speech is sent without a review step, so a misheard sentence reaches the model as heard. It is always a message, never a command or an approval: file changes and commands still wait for a typed `y`. A transcript that starts with `/` is refused, and a leading “Raven,” is dropped, so it never starts a personal draft. `/listen` waits through silence, says why when a recording fails, and ends when an answer is cancelled, fails or is cut off. Spoken and typed messages share one conversation and the same tools. Listening works only while you talk to Raven, not to a peer.

Switching to a model that requires normal memory pressure stops voice before loading. If the switch fails, use `/voice` to start it again.

While voice is on, Raven asks the model for one or two short sentences to simple questions, for typed messages too. Ask for detail to get a longer answer. Calculations and file operations work as they do without voice. Shorter answers can occasionally miss the point of a question.

Audio is never written to disk. With `/voice` the microphone opens only when you press Enter. [`/duplex`](#talk-over-raven) keeps it open all the time. During `/listen` it is open whenever the status shows Listening, including through silence, and anyone nearby can be heard. It is closed while Raven thinks and speaks, so only a key interrupts it. One recording lasts at most 30 seconds. The voice is Indonesian and reads other languages with it. Code between backtick fences is not read aloud.

### Talk over Raven

`/duplex` keeps the microphone open while Raven speaks, so you can interrupt by talking (barge-in). It needs the full-screen terminal. Raven pauses as soon as it notices you, reads what you said and then decides.

| You say while Raven is talking | Effect |
| --- | --- |
| "iya", "oke", "hmm" | Raven continues |
| "stop", "berhenti", "cukup" | The answer ends |
| "tunggu", "sebentar" | The answer waits up to 15 seconds for "lanjut" |
| Anything else | The answer ends and Raven replies to the new message |

Esc or Ctrl+C silences Raven. Pressing it once Raven is quiet closes the microphone, as does `/voice` or choosing a peer. Until then the microphone is open all the time. Whatever people nearby say is transcribed on this computer, and anything that sounds like a message goes to the local model. Speech never answers an approval. Raven ignores incoming speech while you have unsent text. If an approval arrives while you are typing, Raven denies it automatically.

An echo canceller removes Raven's own voice from the microphone. It learns the room during the first two seconds of speech in a session, and you cannot interrupt by voice until then. The louder Raven is compared with you, the less it hears of you: short words can be missed. Turn the volume down or use headphones. This mode was tested in simulated rooms, not yet with a real speaker and microphone.

## Limits

- Output defaults to 4,096 tokens per step for Qwen3.5-4B Reasoning and 2,048 otherwise. `--max-tokens` accepts 1–4,096, applies to every step including tool calls, and is limited by the active context. A file write longer than the ceiling is cut off and not executed; Raven reports it and asks the model to split the write. Prompt text is bounded to 192 KiB for the verified Default and 16 KiB for other models. The Default and the `qwen4exp` profile use 600-second generation limits, with 180 seconds for generic models. Multi-step tool turns can take longer.
- Historical recall is bounded, and compaction or longer prompts can add substantial latency. Cancelling a prompt can take until the current llama.cpp prefill batch ends.
- Custom models depend on llama.cpp build and template compatibility and available memory. Reasoning mode and model size give no assurance of answer quality. Calls read from reply text are one per step. A reply that starts like a call (`<tool_call>`, `{` or `[`) is shown only when complete. A malformed call ends the turn with an error.
