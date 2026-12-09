# v0.1.0 qualification checklist

This is a preparation checklist, not a claim that v0.1.0 is ready.

- [ ] Confirm copyright holder and review third-party terms, including the exact local Qwen4 artifact hashes if used.
- [ ] Review the entire public Git history and branches for secrets and personal data; rotate any exposed credentials.
- [x] Regression CI at code revision `cc915cc2` passed 172/172 tests on Linux/Python 3.12 ([run](https://github.com/muhdaldiansyah/raven/actions/runs/48283242610)). Recheck the final candidate before merging.
- [ ] Run a fresh installation in a separate workspace on Apple Silicon, including the real download, checksum and first chat.
- [ ] Walk through interactive chat, model switching, reasoning, cancellation, /reset and /quit on actual hardware.
- [x] Existing Linux subprocess tests verify normal exit, EOF, SIGTERM/SIGHUP, startup failure and forced child termination with a fake inference server. Existing POSIX SIGKILL test explicitly verifies orphan-lock protection; hard parent-death cleanup is not implemented.
- [ ] Requalify graceful exit and cancellation with the real server on Apple Silicon. Decide whether hard parent-death cleanup is required before release.
- [ ] Measure cold startup, TTFT, decode throughput and memory for starter and optional models; record hardware, model, runtime, context and methodology.
- [ ] Qualify web search on a fixed query panel; record timeouts, citations, irrelevant sources and unsupported answers.
- [ ] Capture an actual terminal screenshot without personal data, and review README claims against results.
- [x] Retired the paused advisor/acquisition paths in `cc915cc2`; existing local models and saved selections remain supported. The optional `--advisor` and hidden `--skip-advisor` flags are removed. Tests for removed capabilities were retired; local model switching and performance tests remain.
- [ ] Confirm Linux/Windows wording matches observed evidence; run live smoke tests where possible.
- [ ] Confirm release scope and approve merge/tag separately.

Do not publish benchmark figures or a platform guarantee from mock tests. A failed retrieval is not a verified answer. Existing user models and settings must not be deleted to make a clean install.
