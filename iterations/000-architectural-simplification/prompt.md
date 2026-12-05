# Iteration 000 · Architectural simplification

Establish a small, reliable baseline for local AI research. Audit the current checkout, contrast it with `8637d410c4576363879d8abafef25285714003df`, independently run both offline baselines, and preserve the actual starting point in Git.

Retain Qwen3.5-4B and Kapitsa, managed lifecycle and external loopback endpoints, terminal chat with bounded history, and scoped GitHub listing, exact counts, and repository metadata. Keep permission and argument checks independent of model output. Validate repository identity and mark partial results. Preserve deadlines, bounded subprocess execution, credential handling, and process ownership verification.

Use one model call per turn. A GitHub turn may select one authorized read and render GitHub data deterministically. Keep the data structured for future research. Defer PR inspection, repository creation, general file tools, persistent facts, checkpoints, record continuation, calculation and record plans, structured requests, and autonomous execution. Keep deferred implementations recoverable through Git instead of carrying compatibility code.

Verify retained behaviors offline and with the local model and authorized GitHub reads where available. Compare live discovery against direct GitHub CLI output. Document changes, limitations, and qualification status. Commit with `refactor(core): establish minimal Raven baseline (iteration 000)` and push only after reviewing the intended branch and diff. Stop after this iteration.
