# Phase 08 — final integration qualification

Status: LINUX_INTEGRATION_QUALIFIED_WITH_EXTERNAL_BLOCKERS (final reviewed integration test passed; final commit regression required before merge).

## Scope and evidence before final review

- Phase 00: modular architecture, baseline 78 tests, final 82.
- Phase 01: actual WhichLLM 0.6.10 CLI on Linux CPU-only, 83 tests incl. temporary live gate.
- Phase 02: real adapter and cache round-trip, 91 tests.
- Phase 03: real provider screening, 100 tests.
- Phase 04: actual optional environment setup and cache reuse, 105 tests.
- Phase 05: four category selector with actual prompt-toolkit pipe input, 107 offline tests.
- Phase 06: real Hugging Face metadata and fresh hardware detection, 115 tests (no weights), 114 offline.
- Phase 07: 119 offline tests; main regression 48065052249 succeeded.

## Review findings and fixes

1. Resume validation checked only the range prefix. Require exact start, end, total and declared content length; final hash still required.
2. Hashing a large part file could not be interrupted. Add cooperative cancellation during hash calculation.
3. A corrupted complete private staged file could block every retry. Remove rejected private staging bytes, never published models.
4. A fresh recommendation cache could suppress repair of a missing advisor environment. Verify environment even on cache hit; repair without rediscovery.
5. Performance cache could retain arbitrary extra identity fields from externally modified JSON and report success on a rejected oversized write. Validate identity fields and fail the write explicitly.
6. Add a TUI integration journey covering confirm screen, cancellation without network, real staging and hashing with fake transport, failed activation rollback, successful retry without duplicate download, subsequent chat and observation persistence.

## Qualification boundaries

The cross-module journey uses synthetic GGUF and mocked model server/HTTP/metadata/hardware responses. No actual full-size model transfer, actual llama.cpp inference, macOS or Windows native runtime tests have been established by the Linux CI suite. Conservative RAM checks run while the previous model is active, so viable models may be excluded. Current policy filters known metadata before downloading, and screens actual architecture after transfer; an unsupported model may be downloaded then rejected. Third-party dependency transitives are not hash locked. Disk reserve and speed floors are provisional. Observed decode rate is runtime telemetry, not a comparative benchmark. Default is the pinned filename when present; existing custom-only installations can omit it. Do not describe this as fully hardware-qualified.

## Local acceptance checklist

On the target machine, update main, run install.py (or use --skip-advisor to opt out), then run.py. Confirm /model shows four categories, browse offline, cancel confirmation without a network request, download a small supported recommended artifact if eligible, verify the previous model is restored on a failed load, and check actual /status after three successful non-search responses of at least 32 completion tokens. Confirm restart uses the saved selection. Record hardware, runtime tag, model identity, actual decode rates, and any errors. Do not use --force unnecessarily; it can redownload the default runtime/model. Windows and macOS acceptance must be reported separately.

## Recorded integration result

Commit 52b9d3c: 122/122 PASS in 6.420 seconds, including the cross-module acquisition journey. https://github.com/muhdaldiansyah/raven/actions/runs/48065675449

The final test cleanup corrects the failure-path scheduling callback so a failed assertion exits the TUI rather than leaving a stuck test. The final commit must pass its own CI gate.
