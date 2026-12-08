# Phase 04 — Installer integration

Normal install.py invokes optional advisor setup after the required runtime, default model, TUI and DDGS steps. --skip-advisor opts out; --dry-run only reports the plan; --force refreshes both profiles. Ordinary installation uses a valid seven-day cache and skips provider installation/discovery if both profiles are fresh. Failed profiles retain previous cache files. Core installation success does not depend on the advisor. A KeyboardInterrupt still cancels installation.

WhichLLM 0.6.10 and dbgpu[fuzz] 2025.12 live in a workspace-local virtual environment. All distributions must be wheels except the pinned source-only dbgpu. Transitive dependencies are not yet hash locked. This optional provider is third-party code, not a sandbox. Environment construction uses a rollback directory and verifies package versions/import before accepting the environment. Native macOS and Windows installation remain unqualified. No generated recipe executes and no recommended weights download. run.py remains unchanged.

Each profile is cached separately, preserving old data on refresh failure. Cache stores up to 30 normalized provider rows; policy returns at most ten candidates, three visible later. Current disk is checked for the installer summary. The next phase will read the cache and perform policy filtering offline; acquisition and architecture validation remain separate.

## Live qualification

Linux CPU-only run 48058903808 at a17e4dd: 105/105 PASS in 15.681s. Actual isolated environment installed and validated; Fast normalized 4 rows (3 recommendations), Usable normalized 30 rows (10 recommendations), zero malformed rows rejected. Both cache files loaded; second preparation did not reinstall or discover; no model or runtime assets downloaded in the isolated test. Temporary network gate removed following qualification. Native macOS/Windows remain unqualified. https://github.com/muhdaldiansyah/raven/actions/runs/48058903808
