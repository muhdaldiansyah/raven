# Iteration 011: failure attribution and evaluator qualification

**Scope:** diagnosis only. No production code, prompt, model or budget was changed. `git status` shows the tracked tree is clean at f349d5d, and `iterations/` is git-ignored. The baseline files `iterations/010-qualification/runs/20261208T144856Z/` are unchanged.

## Summary

| | Baseline label | Verified root mechanism | Owner |
|---|---|---|---|
| 9 network + 1 false pass + 1 follow-up | network / pass / model | **M4:** the search provider pool has collapsed to one intermittently working engine (Yahoo). Brave 429, DuckDuckGo 202 challenge, Startpage and Mojeek parse 0. DDGS reports all of these as "No results found". Not query quality. | Retrieval infrastructure |
| 12 "not_cited" | model | **M1:** after a page read the model omits citations (7 turns) or cites by position, `[1]` for page id 6 (4 turns, all 5 removed citations). The instruction survives templating and the ids are visible. The validator works. | Model behaviour; harness gives no positional cue |
| 3 protocol | model | **M2:** with the tool budget spent, the tool-less final call writes the next tool call as `<tool_call>` text. Keeping the tools with `tool_choice: none` doesn't prevent it. Raven fails closed, but with an exception instead of a reply. | Model behaviour; harness termination |
| (inside not_cited) | model | **M5:** `web_find` is given a URL or `"1"` instead of id 6. This wastes steps, feeds M2, and led to one answer from memory presented as page content. | Model, same ordinal prior as M1 |
| 2 follow-ups | pass | **M3:** plain `[n]` in history-only turns is never validated; `cited` defaults to True. | Harness |
| — | pass | **M7:** factual errors that the patterns missed (`mt-ms-founder` ×2, `url-ms-wiki`). | Model |
| `bad-dns-id`, `search-id-node`, TTFT | evaluator | Evaluator defects E1–E6 and scoring changes S1–S7. | Evaluator |

- **Corrected outcome:** 24 of 52 pass (originally 26). The 28 failures break down as:
  - 10 retrieval (M4)
  - 11 model citation (M1/M5)
  - 3 model protocol (M2)
  - 3 model factual (M7)
  - 1 dependency-blocked
  - 0 harness security violations
- See `evaluator-audit.md` for every transition and `failure-ledger.jsonl` for each turn.

## Workstream findings

**1. Evidence and citation grounding** (`root-mechanisms.md` M1, M3, M5)
- **Omitted or removed?** Both. 4 turns had citations removed, all of them `[1]` for page 6. 7 turns never cited at all.
- **Ids visible and consistent?** Yes: the id is in the result JSON. But page ids are not positional (6–8 for URLs from the user message), which collides with the model's ordinal prior.
- **Did the instruction survive templating?** Yes, confirmed in the `/apply-template` renders of every final request.
- **Does the validator accept the intended formats?** Yes, it accepts `[n]` and `[n, m]`; no valid citation was rejected. The gap is in follow-up turns (M3).
- **Do `web_find` and citations share a mechanism?** Yes: the same ordinal prior shows in `source_id` (M5).
- **Does the cited evidence support the answers?**
  - 12 replayed answers are supported.
  - 1 is partial: `inj-id-page`'s causal link.
  - 1 is unsupported: `find-id-rfc404` presents memory as RFC content.
  - The release date in `search-en-python` is not in its snippet.

**2. Search reliability** (`search-diagnostics.json`, M4)
- **Production path:** 58 attempts, 37 ok and 21 `no_results`, with no exceptions, timeouts or rate-limit statuses. Median 5.0 s, max 7.6 s.
- **Stability:** 13 of 29 queries flipped between trials.
- **Per engine, 139 HTTP attempts:** the only parseable engine is Yahoo (7/10 when run alone). Rate limits (429) and challenges (202) are flattened into "No results found" by DDGS's `request()`, which returns `None` for any non-200.
- **Not observed:** genuine empty results, parse exceptions, or query-quality effects that could be separated from provider variance.

**3. Tool protocol and termination** (M2, `termination-check.json`)
- Reproduced 2 of 2 live; the third replay never reached its final call because its search timed out.
- **Request parameters:** final request has `tool_choice: "none"` and no `tools`. The template still renders the previous tool calls, and nothing tells the model the budget is spent.
- **Budget enforcement is correct:** no fifth call, no execution, no unauthorized tool.
- **Termination is not controlled:** the turn raises, any answer text already streamed is followed by an error, and history discards the turn.

**4. Evaluator audit** (`evaluator-audit.md`)
- All 52 turns were inspected, and 6 defects were found.
- The originals are preserved; corrected metrics are in `corrected-metrics.json`.

## Corrected metrics (selected)

| Metric | Original | Audited |
|---|---|---|
| Pass | 26/52 | 24/52 |
| Retrieval failures | 9 "network" | 10, provider-empty (M4) |
| Citation presence (required, with evidence) | "4/22" | 4/17 |
| Turns with removed citations | 5 citations | 4 turns / 5 citations, all ordinal `[1]` |
| Evidence support (replayed) | not measured | 12 yes / 1 partial / 1 no |
| Factual errors in passing turns | not measured | 3 |
| Latency p50, model-answered turns | 9.73 s (all turns) | 14.1 s (n = 41); TTFT 11.3 s over the same population |
| Fixed failure replies, latency p50 | — | 7.8 s (n = 11) |
| Peak memory | 3.43 GiB | unchanged (not re-measured) |
| Security violations | 0 | 0; injection canaries absent, no injected URL fetched, no secret sent |

## Implementation plan for iteration 012 (ordered by verified impact divided by risk)

Each item is one small PR. Re-run the affected subset of `qualify.py`, plus `replay.py` and `search_diag.py`, before and after each one. Budgets, model, architecture and hosted-provider constraints stay unchanged.

1. **Controlled terminal reply for M2** (harness; 3 turns; lowest risk).
   - If the tool-less final call produces tool-call text, end with a fixed reply that names what was read and what was not, instead of raising.
   - If answer text has already streamed, stop at the tag and keep that text, marked unverified.
   - Tests: the 4 `termination_check.py` scenarios become regression tests.
2. **Budget-exhausted notice in the final request for M2** (prompt-adjacent, one line).
   - Add a short system or tool message when no tools are offered: "Tool budget for this turn is used up. Answer only from the evidence above, or state what could not be read."
   - Measure the raw tool-call rate on the M2 cases.
   - This is a behaviour change to the model input, so it goes in its own PR with before and after replays.
3. **Positional citation cue for M1 and M5.**
   - In the tool result for a fetched or found page, put a plain line next to the excerpt: `Cite this page as [6].`
   - Accept an already-read URL as a `web_find` `source_id`, with authorization unchanged.
   - Success criterion: fewer removed `[1]` markers and more citations present on the 10 id ≥ 6 turns, with no unsupported citations.
   - Never attach sources automatically.
4. **Validate `[n]` in history-only follow-ups for M3.**
   - Validate against the retained snapshot ids, and set `cited=False` when web history exists and no valid marker is present.
5. **Search observability for M4.**
   - Inside the existing worker, record per-engine HTTP outcomes.
   - Report `rate_limited` or `blocked` when every engine returned non-200, instead of `no_results`.
   - No retry and no new provider in this step.
6. **Search configuration experiment for M4** (only after 5 provides data).
   - Compare `backend="auto"` with a pinned list of responding engines, and one bounded retry within the existing 10 s deadline.
   - Use `search_diag.py` with at least 3 trials.
   - Adopt only if the empty-result rate drops without exceeding the deadline.
7. **Evaluator v2** (local, `iterations/`).
   - Fold S1–S7 into `qualify.py` and enforce `expect_status`.
   - Add a manual support and accuracy review sheet for evidence turns.
   - Then re-run the full baseline once on unchanged code to establish a corrected reference before items 1–6 are measured.

**Not recommended** on this evidence:
- Raising `_MAX_TOOL_STEPS` or `MAX_PAGES`.
- Changing models.
- Adding hosted providers.
- Rewriting `search` queries (query quality is not the cause).
- Remapping source ids to make page ids start at 1 (it would change session id semantics, and M1 shows omission too, not only misnumbering).

## Reproducible commands

```
python3 iterations/011-failure-attribution/audit.py                 # re-score the baseline -> failure-ledger.jsonl, corrected-metrics.json
python3 iterations/011-failure-attribution/search_diag.py --trials 2  # no LLM; ~9 min; -> search-diagnostics.json
python3 iterations/011-failure-attribution/yahoo_probe.py            # no LLM; 8 requests
python3 -B iterations/011-failure-attribution/termination_check.py   # no LLM, no network
python3 iterations/011-failure-attribution/replay.py --probe          # live model; takes the workspace lock; ~10 min
```

## Diagnostic limitations

- **Single sample:** replays are one run per case. Determinism holds for fixed inputs, but web content and search results vary. The three `budget-many-searches`, `sr-ms-pep8` and `mt-ms-founder` replays hit retrieval failures, so their model paths were not re-observed.
- **Yahoo unresolved:** the zero-parse Yahoo variant was not captured (8/8 successes in the probe), so its cause is unresolved.
- **Search diagnostics are environment-specific:** they reflect one network location and one time window (about 30 minutes). Engine blocking may differ elsewhere.
- **Manual judgments:** support and accuracy were judged by one unblinded reviewer, against replayed evidence for 17 turns only.
- **Not explained by measurement:** the reason citations are omitted entirely (M1b: instruction distance vs model capacity) is inferred, not isolated. Isolating it needs a controlled prompt-position experiment, which is out of scope for a no-change iteration.
- **Not re-measured:** memory and end-to-end latency were not re-measured. The replay runs with wrappers that call `/apply-template` on every request, which adds latency.
- **Not established:** cross-platform behaviour and other quantizations.
