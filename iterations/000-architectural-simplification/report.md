# Iteration 000 · Architectural simplification

**Status: QUALIFIED**

The objective was a small, reliable baseline for local conversation and scoped GitHub repository discovery. The starting commit was `8ec50f30da8f2de17e56d22d7e2b2e33a246b174`, preserved by the local tag `iteration-000-baseline` and by this iteration's parent. The starting tree was clean. Compared with the brief's `8637d410c4576363879d8abafef25285714003df`, HEAD added persistent chat memory, GitHub intent checks, and eight tests. Isolated offline runs passed 73/73 tests at the earlier commit and 81/81 at the actual starting commit.

## Architecture

At baseline, `__main__.py` translated terminal and JSON input into a shared runtime. Chat streamed a completion with recent turns. GitHub used a buffered completion to propose a tool, checked intent and grants, dispatched through `gh`, then rendered evidence. The runtime also managed file tool loops, output contracts, resumption, and delivery. `files.py` handled scoped I/O, `state.py` held both facts and checkpoints, and `contracts.py` mixed shared validation with calculation and record selection. Those additional paths carried most of the coupling.

The final implementation uses one completion per turn. Chat returns model text. In GitHub mode the model may select one operation. The runtime checks intent, GitHub independently validates the tool and grant, then retrieves structured data and renders it directly. Results include the verified owner or repository identity, repository URLs where applicable, and the partial-list status. This leaves a structured result available for future analysis without a second model call.

| Location | Responsibility |
| --- | --- |
| `raven/__init__.py`, `raven/__main__.py` | Package and terminal entry point, mode switching, bounded history, output |
| `raven/runtime.py` | Single turn, budgets, GitHub dispatch, classified outcomes |
| `raven/model.py` | Bounded loopback HTTP, model discovery, response and stream validation |
| `raven/launcher.py` | Kapitsa settings, process startup and shutdown, ownership and orphan recovery |
| `raven/github.py` | Grant enforcement, fixed read commands, credential boundary, result validation and rendering |
| `raven/contracts.py` | Shared input validation and classified errors |
| `tests/` | Chat, transport, launcher and GitHub fixtures |
| `iterations/`, `README.md`, `pyproject.toml` | Iteration evidence, user documentation and packaging |

The launcher is unchanged. The reference configuration is macOS Apple Silicon, Kapitsa 0.2.43, Qwen3.5-4B MLX 4-bit, loopback HTTP, an 8,192-token context, two slots, and a 4 GiB disk cache. The runtime uses the standard library. Kapitsa and its assets are required for managed mode, and `gh` is required for GitHub discovery. Setuptools is a build dependency.

## Scope and interfaces

Interactive chat, single prompts, `--max-tokens`, paired `--endpoint` and `--model`, `/help`, `/reset`, `/quit` and `/exit` remain. `--github-owner` grants list and count for one owner. `--github-repo` grants metadata for one repository. `/chat` and `/github` switch modes in a granted session.

| Removed interface | Deferred behavior |
| --- | --- |
| `--github-create`, `github_create_private` | Private repository creation, confirmation and reconciliation |
| `github_open_prs` under `--github-repo` | Pull request inspection. Its query, validation and rendering had no remaining callers |
| `/remember`, `/memory`, `/forget`, `--no-memory` | Persistent chat facts |
| `--request FILE` and `--request -` | JSON `ask`, `calculate`, `select`, `correct`, `recall` and `ack`. This includes output contracts, record continuation, stored facts, delivery and checkpoints |
| `read_text`, `write_text`, `--cache` | Scoped file I/O and opt-in request prefix reuse |

The file and state modules were removed as a unit after their callers were removed. Existing memory and checkpoint files are left untouched. There are no user-directed filesystem or GitHub mutations in either mode. Kapitsa and the launcher still use local cache and ownership files for managed inference.

| Measure | Starting tree | Iteration 000 |
| --- | --- | --- |
| Python modules under `raven/` | 9 including package marker | 7 including package marker |
| Source lines under `raven/` | 2,874 | 1,600 |
| Third-party Python runtime dependencies | 0 | 0 |
| Execution paths | Chat, GitHub, structured inference and tools, deterministic JSON and state operations | Chat and scoped GitHub reads |
| Model tools across all grants | 6, including file and GitHub reads and writes | 2 GitHub tools, 0 in chat |
| Supported operations | Chat, GitHub list/count/metadata/PRs/creation, structured inference, file operations, calculation, selection and state operations | Chat, GitHub list/count/metadata |
| Offline tests | 81 passed | 48 passed |

## Verification

The final offline suite passed on macOS arm64 with Python 3.15.2. A fresh editable install built successfully and its `raven --help` ran. Fixtures cover CLI admission, bounded history, streaming and token usage, model identity and failure handling, signal and process lifecycle, duplicate prevention, all three GitHub reads, malformed arguments, unauthorized targets, partial results, timeouts, and rejection of mutation tools. GitHub fixtures assert that no subprocess starts on denied dispatch and that the tool list contains only the granted reads.

| Classification | Coverage |
| --- | --- |
| Retained | Managed and external lifecycle, process identity, terminal streaming and formatting, chat history, GitHub response validation, output bounds and error classification |
| Adapted | CLI tests reject retired flags. Shared completion and timeout tests now use the chat path. GitHub inventory, metadata, mode switching and guard cases exercise the reduced tool set. PR and creation prompts now test refusal, and empty inventory is distinguished from an out-of-scope request |
| Retired | GitHub creation, confirmation PTY, mutation deadlines and reconciliation because there is no mutation path. PR retrieval and pagination because the tool is gone. File scope and publication, fact storage, checkpoint recovery and replay, deterministic plans, schema and exact output, and continuation tests because those paths were removed. Multi-request budget assertions were replaced by a one-completion check and token-bound validation |

Live verification used the local Kapitsa runtime and authorized GitHub CLI credential. Managed single-prompt chat returned a response. An interactive PTY session streamed a reply, reset, handled SIGINT during generation, and exited without leaving its server alive. An external client used the same running server and left it alive. Both list phrasings matched the ordered repository entries from direct `gh repo list`, the count matched a direct owner-scoped GraphQL query, and metadata matched direct `gh repo view` for the authorized project repository. All live GitHub operations were reads.

## Limits and next experiment

GitHub lists show at most 200 repositories, with an additional entry used to detect partial results. Repository visibility and exact count depend on the active GitHub credential. The model may misinterpret a request, and the English and Indonesian intent checks cover common phrases only. Tool and grant validation enforce the actual boundary. Forced termination can leave a managed server until the next startup. Recovery requires verified ownership, with the existing residual PID identity race on macOS.

The main simplification came from removing execution paths with different contracts. Process ownership and transport validation remain substantial because they protect retained behavior. Model routing and deterministic results should continue to be measured separately.

For Iteration 001, measure list, count, metadata, and refusal selection using a fixed multilingual prompt set and independent expected tool calls. Report misroutes and refusals separately from GitHub data parity before considering any new knowledge operation.
