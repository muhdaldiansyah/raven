# Raven development guide

There is always a better way to understand.

- Humility: distinguish measured facts, estimates, and unknowns. Do not claim unsupported capabilities or qualification.
- Curiosity: investigate the root cause and compare existing solutions before adding code.
- Simplicity: prefer cohesive modules, explicit control flow, and the standard library when sufficient. Add complexity only for demonstrated value.
- Adaptability: preserve user-selected models and account for actual hardware and runtime capabilities.
- Purpose: each feature, dependency, file, and abstraction must have a clear responsibility.

## Engineering constraints

- Keep `python3 install.py` and `python3 run.py` as the entry points. Preserve the existing minimal terminal UX.
- Maintain one active inference server, local-first operation, bounded tool execution, and explicit user control.
- Keep source, models, runtime binaries, generated state, and tests separate. Do not commit user data or downloaded assets.
- Prefer modules of 50–300 lines. Review modules above 400 lines and consider extraction above 600 lines when responsibilities are separable. These are review triggers, not reasons to fragment cohesive code.
- Avoid circular imports, generic utility buckets, framework layers, and premature extension points.
- Keep behavior-preserving refactors separate from new features. Preserve existing safety checks, process cleanup, cancellation, model-switch rollback, conversation context, and streaming.
- Run the existing regression suite before and after extraction. Report real results and blockers. Mocked tests do not establish live inference or cross-platform qualification.
- Do not execute third-party model recipes or silently download/switch models. Do not treat hardware estimates as guarantees.

See [architecture](docs/architecture.md) for the current boundaries and qualification status.
