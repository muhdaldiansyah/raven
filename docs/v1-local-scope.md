# Raven V1: local chat only

Decision: defer all web retrieval and model tool execution. Preserve the previous implementation at branch `archive/web-retrieval-pre-v1` (commit `39b261c5128e8f268192962bec5fa21d6e5cadc5`). V1 does not depend on the reliability of external search services.

## Baseline

- Main at `39b261c5128e8f268192962bec5fa21d6e5cadc5`; existing GitHub regression workflow [48492556096](https://github.com/muhdaldiansyah/raven/actions/runs/48492556096) completed successfully. This is prior CI evidence, not a new local test run.
- The observed news search timeout is a symptom, not a proven provider root cause.
- Direct clone from the editing environment is unavailable (DNS/network); live MacBook inference cannot be run here.

## Coupling and staged removal

1. Preserve a Git ref. Do not modify model assets, runtime profiles or user state.
2. Disable tool offering in CLI, plain/TUI conversation, and prefix warmup. Remove misleading UI labels. This is an intermediate isolation step, not release-ready.
3. Remove web orchestration, source snapshots, search-specific rendering, configuration and installer dependency; retain context fitting, cancellation, stream validation and measured performance reporting.
4. Move search-specific tests out of the active suite (preserved in archive); replace mixed tests with coverage of local-only behavior. Update README, development guide, CI and install dry-run.
5. Require green regression CI and local live validation before release. No merge while qualification is incomplete.

## Acceptance criteria

- No tool schemas in chat or warmup, no tool execution, no outbound requests during ordinary chat.
- Clean install does not require DDGS; existing workspace assets are preserved.
- Current-date questions receive a candid offline limitation rather than invented live evidence.
- Single-prompt and interactive paths preserve streaming, cancellation, reasoning mode, model selection, rollback, bounded RAM context and telemetry.
- No web-search claims in active UI or release documentation. Web retrieval is a separate future research project, not a hidden V1 feature.

The original search tests and modules are preserved in the archive branch. Retired tests cover capabilities intentionally absent in V1; offline regression tests retain streaming, context, cancellation, model management, installation, and rejection of unexpected structured tool calls.
