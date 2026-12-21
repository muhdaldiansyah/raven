Run from root with PYTHONPATH=. python3 -B benchmarks/verified/live.py NEW.jsonl [IDs...].
Rows 1–12 are development smoke, 13–40 protected. Same order and fresh session/workspace per row.
One warm auto server per arm, no shared history or results. Common template prefix reuse may persist.
Temperature 0, seed 271828, 192 tokens per step. Freeze before baseline.
Require zero turn status and exact trimmed case-insensitive regex, plus successful read/query for file answers.
Write cases require exact trimmed artifact. Python score uses restricted expression interpreter and four inputs.
Review successful-looking incorrect or incomplete answers manually across all cases, separate formatting misses.
Compare paired wins/losses, first vs last text drafts where available, timing and resource medians.
Keep raw traces local. Do not use protected errors to tune prompts.

Smoke correction before application edits: Raven can supply absolute paths inside the temporary
workspace. Allow the same exact destination in either spelling. Use an independent matching
write block (IDs 10 30 31 37 38) on both arms, superseding the initial relative-only policy.
