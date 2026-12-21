# Matched local runs

Run from root with `PYTHONPATH=. python3 -B benchmarks/task_recovery_v3/live.py NEW.jsonl`.
Order is history (original V2 tasks with corrected absolute fixture approval), dev, protected.
One server per run, reset history, new isolated workspace for each task with workspace tools.
Never pass expected results into Raven. Only write/edit the one named fixture destination.
No approvals for process, delete or external access. Same installed auto runtime and 32768 context,
temperature 0, seed 271828, MTP depth 4, no thinking, 192 tokens per step, production deadlines.
Strict trimmed full regex ignoring case, plus a successful read/query for workspace answers.
Writes checked by trimmed content and, for new tasks, successful effect. Python uses a constrained
AST interpreter and four sample inputs, no generated code execution. V2 scoring unchanged for its cases.
Report exact paired wins/losses and two-sided binomial test on discordant pairs, by partition.
Manual audit wrong assertions, incomplete actions and invalid tool attempts separately.
Do not inspect protected rows before final candidate completes. Keep all raw logs local.
