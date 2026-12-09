# v0.1.0 qualification checklist

This is a preparation checklist, not a claim that v0.1.0 is ready.

- [ ] Confirm copyright holder and review third-party terms, including the exact local Qwen4 artifact hashes if used.
- [ ] Review the entire public Git history and branches for secrets and personal data; rotate any exposed credentials.
- [ ] Run regression CI for this branch and inspect all failures.
- [ ] Run a fresh installation in a separate workspace on Apple Silicon, including the real download, checksum and first chat.
- [ ] Walk through interactive chat, model switching, reasoning, cancellation, /reset and /quit on actual hardware.
- [ ] Verify graceful SIGTERM/SIGHUP cleanup and investigate hard parent death; distinguish SIGKILL from normal exit.
- [ ] Measure cold startup, TTFT, decode throughput and memory for starter and optional models; record hardware, model, runtime, context and methodology.
- [ ] Qualify web search on a fixed query panel; record timeouts, citations, irrelevant sources and unsupported answers.
- [ ] Capture an actual terminal screenshot without personal data, and review README claims against results.
- [ ] Confirm model recommendation and automatic acquisition are excluded from the release; local manual GGUF selection remains available.
- [ ] Confirm Linux/Windows wording matches observed evidence; run live smoke tests where possible.
- [ ] Confirm release scope and approve merge/tag separately.

Do not publish benchmark figures or a platform guarantee from mock tests. A failed retrieval is not a verified answer. Existing user models and settings must not be deleted to make a clean install.
