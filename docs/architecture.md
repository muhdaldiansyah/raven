# Raven architecture

Raven is a minimal terminal interface for local intelligence. Its development philosophy is: There is always a better way to understand.

## Current source layout

```text
run.py, install.py           # stable six-line entry points
raven/
  app.py                     # CLI and application lifecycle
  errors.py, paths.py        # operational errors, workspace paths and locking
  text.py, glyphs.py         # shared sanitization and encoding-aware glyphs
  setup/
    installer.py             # installation orchestration
    assets.py                # pinned runtime/model catalog
    download.py, archive.py  # verified acquisition and extraction
    dependencies.py          # workspace-local packages
    advisor_setup.py         # optional installation-time discovery
  engine/
    server.py, process.py     # managed server and process cleanup
    control.py, context.py   # readiness, capabilities, token accounting
    sse.py, stream.py        # bounded inference protocol
  models/
    registry.py, manager.py  # local model discovery, settings, switching
    advisor.py, advisor_provider.py, advisor_cache.py
    recommendation.py        # compatibility and ranking
    acquisition.py, gguf.py  # verified recommended artifacts
    performance.py           # local decode observations
  chat/
    session.py, turn.py      # bounded history and chat/tool orchestration
    reading.py               # turn-scoped readable sources, page budgets
  tools/
    config.py, protocol.py   # pinned dependency, schema and privacy
    evidence.py, citations.py
    web_search.py            # isolated DDGS worker, shared worker runner
    web.py                   # URL policy, pinned transport, isolated fetch worker
    extract.py               # bounded page extraction and passage selection
  tui/
    app.py, plain.py         # event/session coordination, plain interface
    commands.py, selector.py # slash commands and model selection
    catalog.py               # offline category browsing
    dependencies.py          # lazy terminal dependency loading
    view.py, chrome.py       # layout and status/menu presentation
    layout.py, render.py     # width-aware styling and turn rendering
    markdown.py, stream.py   # incremental Markdown and scrollback
tests/                       # regression and entry-point tests
docs/                        # engineering decisions
models/, bin/, .raven/       # ignored local assets and generated state
```

## Dependency boundaries

Entry points call orchestration. The TUI delegates to chat and model management. Chat uses engine and tools; model management owns the active runtime. The engine uses the model registry, shared workspace contracts, shared terminal glyphs for its startup spinner and the model-independent context-size constant in chat/session.py. Engine modules do not import the interactive TUI. The isolated web search and fetch workers import their own modules directly, not the CLI; the fetch worker runs with `python -I` and imports only the standard library, extract.py and lxml from the workspace search environment. Setup imports the pinned dependency declarations but does not load prompt_toolkit or DDGS until needed. The core runtime dependencies remain unchanged; the optional WhichLLM environment is installed separately.

Keep imports acyclic. Shared paths, text and glyphs must not depend on higher-level modules. Keep the current single active model; the advisor supplies candidates, not runtime ownership.

## Storage and invariants

Retain the existing flat single-file GGUF layout in models/, binaries in bin/llama/, workspace-local packages, config and lock in .raven/. No migration or silent recommended-model download/switch. Preserve the pinned default Qwen3.5-4B Q4_K_M, llama.cpp b13041, 8192-token context, bounded RAM-only conversation, native tool security, cancellation, process cleanup and model switching rollback. Existing CLI options and terminal interaction remain stable.

## Phase 00 review

Baseline commit: `038ea350d511a6fbd6511f7c7de1b15d4483326a`. The original run.py had 3,768 lines; installer and conversation code lived beside it. The baseline suite passed 78 tests. The extracted TUI and installer entry points now each have six lines. The previous regression run (commit ecb3573) passed 79 tests, including a new search-failure rendering test. The final review adds CLI/import smoke tests and removes the engine-to-TUI glyph dependency. Qualification of this final commit requires its own successful regression run; earlier results are not evidence of its success.

The largest remaining production module is tui/app.py (634 lines), which owns one prompt-toolkit application, its event callbacks and mutable session state. Its rendering and selector are already separate. Splitting the remaining closures would require a new state object and more cross-module event coordination. Retain it for now as a reviewed exception, and revisit the boundary when model-selection behavior changes. The guideline is a review trigger, not a hard line limit.

Verification: `python3 -B -m unittest discover -s tests -v` after preparing workspace-local dependencies. GitHub Actions executes the Linux suite with fake servers and mocked platform-specific paths; live inference, actual Windows process handling, hardware memory/performance and live DDGS availability are not established by these tests.

## Hardware-aware model selection

WhichLLM 0.6.10 has Linux CLI qualification. Discovery runs during installation, with a versioned local recommendation cache and explicit runtime compatibility filtering. Default remains fixed; Fast and Best Quality are candidate lists; Custom remains user controlled. No silent download or switch. Estimated speed, observed decode speed and unknown quality remain distinct. See [Final qualification](final-qualification.md) for the evidence and remaining platform gates.

## Web reading

Ported from the research branch behind PR #16, reduced to what the turn loop needs. The controller, not the model, decides what may be read: search hits shown this turn, URLs in the current user message (at most three, privacy-checked) and sources already in `ConversationSession` snapshots. `ConversationSession` remains the only history; reading state lives for one turn. Tools are offered only while permitted (one search per turn, none after page text is exposed), so an ordinary question still sends one tool schema and costs one inference call. Not ported: hosted search providers, cross-turn page caching, date-window filtering, query rewriting patterns and site-specific parsing.

Qualification: offline regression tests cover URL policy, DNS pinning, redirects, transport limits, parsing bounds, passage selection, authorization, budgets, prompt injection and continuity with a scripted model. One live fetch through the isolated worker succeeded. Live model behavior (whether a 4B model chooses to read, and answer quality) is not yet qualified.
