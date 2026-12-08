# Raven architecture

## Purpose

Raven is a minimal terminal interface for local intelligence. Use the existing TUI and one managed inference server. Keep the entry points stable. The package layout below is a target, not an instruction to create empty directories.

## Baseline

Baseline commit: `038ea350d511a6fbd6511f7c7de1b15d4483326a`.

The current source consists of `run.py` (3,768 physical lines), `install.py` (493), and `conversation.py` (182), assuming a final newline. The five existing test files cover installation, conversation, model management, runtime/TUI, and web search. Their imports and mock targets depend on the current top-level modules, so moving functions without updating their call sites and patch targets can invalidate tests.

The installer imports model discovery, path validation, GGUF validation, and locking from `run.py`. The runtime, model management, streaming, search, chat orchestration, and TUI are also coupled inside that file. Establish a regression baseline before extracting these responsibilities.

## Target boundaries

```text
install.py                  # stable entry point
run.py                      # stable entry point
raven/
  app.py                    # application orchestration
  config.py                 # user preferences
  paths.py                  # workspace paths and containment
  setup/                    # installation, dependencies, verified assets
  engine/                   # server lifecycle, HTTP, streaming, capabilities
  models/                   # local discovery, switching, advisor, downloads, telemetry
  chat/                     # turn orchestration, session and context
  tools/                    # bounded tool dispatch and web search
  tui/                      # input, commands, selector, rendering and status
tests/                      # existing tests and new focused tests
docs/                       # concise engineering decisions
models/                     # ignored user model artifacts
bin/                        # ignored runtime binaries
.raven/                     # ignored generated state and dependencies
```

Create only modules that own existing or newly needed responsibilities. Split cohesive code only when the boundary reduces complexity. Package initialization must not start servers or perform network operations.

## Dependency direction

Entry points call application/setup orchestration. TUI delegates to orchestration, chat and model management; chat/model management use engine and tools. Engine and tools do not depend on TUI. Advisor supplies data to model management and must not control the active server. Shared paths and configuration must not import higher-level modules. Avoid circular imports and compatibility shims that duplicate mutable state.

## Storage and invariants

Keep existing `models/`, `bin/`, and `.raven/` paths during behavior-preserving extraction. Retain the flat single-file GGUF layout and existing configuration, package and runtime lock paths. Do not migrate working files just for appearance. Introduce cache/state subdirectories only when new features need them. Never put model weights into category-specific directories; Fast and Best Quality are logical classifications.

Preserve the pinned default Qwen3.5-4B Q4_K_M, current llama.cpp runtime and 8192-token context, single active model, bounded RAM-only conversation, native tool security, cancellation, process cleanup, and switching rollback. Preserve existing CLI options, TUI behavior, offline operation, and default/custom model selection.

## Phase 00: migration gates

1. Establish philosophy, boundaries and the unchanged baseline test command.
2. Extract one cohesive boundary at a time, starting with the model-independent conversation code or shared filesystem contracts.
3. Separate runtime lifecycle/client and model management; move callers and mock targets together.
4. Extract bounded tool handling and chat orchestration, then TUI rendering/input.
5. Reduce entry points to orchestration wrappers only when script subprocess invocation, workspace root resolution, and all tests remain correct.
6. Re-run the complete regression suite after every extraction. Qualify actual local inference separately.

Baseline command (after workspace-local dependencies are prepared): `python3 -B -m unittest discover -s tests -v`.

Phase 00 is not qualified merely by documenting the architecture. No new model recommendation feature belongs in the behavior-preserving extraction commits.

## Next milestone

After qualification, evaluate a pinned whichllm release against actual JSON output. Discovery belongs in installation, with an optional cached advisor and runtime compatibility filtering. Default remains fixed; Fast and Best Quality are candidate lists, Custom remains user controlled. No automatic model download or switch. Estimated speed and measured speed must remain distinct.
