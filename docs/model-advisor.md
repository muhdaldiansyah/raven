# Phase 02 — Model Advisor

This phase implements a dormant adapter to the Linux-qualified WhichLLM 0.6.10 contract. It is not yet invoked by install.py or run.py.

- `advisor.py`: bounded strict JSON, typed hardware/provenance/candidate normalization. Malformed rows are counted; all-invalid nonempty output fails closed. Unknown benchmark evidence yields a null quality score. Provider commands, local paths and free-form recipe notes are discarded. Split-file, engine-pack, lookup and multi-GPU flags are retained for later policy.
- `advisor_provider.py`: a fixed argv invocation via an isolated workspace venv, exact provider version check, deadline and bounded stdout, process cleanup, CPU-only flags for current Windows/Linux assets. No arbitrary command execution or model downloads. No caller controls provider arguments beyond the profile.
- `advisor_cache.py`: bounded normalized JSON, one atomic cache per profile, seven-day TTL, 5-minute future-clock tolerance, exact schema/provider/context checks. Invalid, missing and expired cache is unavailable. No automatic refresh from run.py.

The seven-day TTL and 45-second invocation timeout are provisional engineering defaults. Cache hardware is a snapshot, not a guarantee of current free RAM/disk. Runtime filtering and hardware identity checks belong to Phase 03. The provider may scan local LM Studio model libraries; their file paths are never retained in the normalized cache. The subprocess uses a workspace XDG cache and strips common Hugging Face and provider overrides. Full sandboxing of third-party Python code is not claimed.

Tests use synthetic provider-shaped fixtures plus real subprocess limit tests; they do not prove live compatibility. A separate live integration run must feed real provider output into this adapter. Neither recommendation ranking nor acquisition/activation is enabled by this phase.
