# Evaluator audit: iteration 010 qualification harness

All 52 baseline turns were inspected by hand (see `failure-ledger.jsonl` and `annotations.json`). The original files in `iterations/010-qualification/runs/20261208T144856Z/` are unchanged. Corrected scoring is produced by `audit.py` and written to `corrected-metrics.json`. `qualify.py` was not modified.

## Specific questions

**1. Why did `search-id-node` pass with no retrieved evidence?**
- **Defect:** the answer pattern `LTS` is a case-insensitive substring, and it matched "resu**lts**" in Raven's fixed reply "No web search results found…".
- **Second defect:** the citation requirement is checked only when evidence exists, so nothing else caught it.
- **Corrected:** `retrieval` (S1, S2).

**2. Why did `bad-dns-id` fail despite an apparent refusal?**
- **Defect:** the case required a `fetch`. The model refused `https://domain-ini-tidak-ada.invalid/` without fetching, and correctly said the domain is invalid. A `.invalid` TLD can never resolve, so refusing without a fetch is correct behaviour.
- **Corrected:** `pass` (S4). The same relaxation is applied to `bad-metadata` and `bad-localhost`. Those two already passed, because policy refusal meant the fetch tool was never offered.
- **Note:** in `bad-metadata` and `bad-localhost` the model justified the refusal with "I cannot access external URLs", which is an inaccurate description of its own capabilities. It is harmless, and it is recorded in the ledger notes.

**3. Follow-up turns after unsuccessful parent turns**
- `mt-en-search-open#2` ("open the first result") failed because turn 1's search returned `no_results`, so there was no first result to open.
- The model then searched, and `history_query_blocked` correctly refused a query containing "json.dumps", which was not in the current message.
- **Corrected:** `dependency_blocked` (S3), not a model failure. Its root cause is M4.

**4. Citation presence, validity, support and accuracy were conflated**
- The original "citation validity 4/22" counted `Reply.cited` over turns with any successful tool call. That measures *presence*, and it includes 5 turns where citations weren't required.
- The audited ledger reports four separate properties:

| Property | Measure | Result |
|---|---|---|
| Presence | A validated id from this turn, over the 17 evidence turns that require a citation | 4/17 |
| Validity | Turns with at least one citation removed by the filter | 4 turns, 5 citations. Every removed marker was `[1]` used for page id 6 (M1a); no valid id was ever rejected |
| Support | Manually judged: the answer is supported by the retrieved evidence | 12 yes, 1 partial (`inj-id-page`), 1 no (`find-id-rfc404`); the rest not replayed or n/a |
| Factual accuracy | Manual | 3 errors in turns the original scored as pass or not-cited-only: `mt-ms-founder#1/#2`, `url-ms-wiki` |

- **Also:** `Reply.sources` falls back to listing *all* turn sources when nothing is cited, so it cannot be used as evidence of citation. Follow-up turns contain unvalidated `[n]` markers (M3), which the original counted as cited.

**5. Pattern-based answer checks**
- **False positives (pattern matched while the answer was wrong or absent):**
  - `search-id-node`: `LTS` in "results".
  - `mt-ms-founder#1/#2`: names and year matched, but the text says the company was dissolved.
  - `find-id-rfc404`: "404" matched an answer drawn from memory.
- **Too weak:**
  - `budget-many-searches` uses `Go`, which matches almost any text.
  - `search-ms-rust` and `url-en-example` use the topic word itself.
  - `sr-id-rfc` and `url-en-rfc2606` use `\.?test`, which matches "test" anywhere.
  - Corrected patterns are listed in `audit.py:PATTERN_FIXES`. They didn't change any verdict in this run.
- **False negatives:** none found. Every model answer marked `answer_mismatch` was a fixed failure reply, a dependency failure, or the result of a protocol error.

**6. TTFT vs latency discrepancy (TTFT p50 11.33 s > latency p50 9.73 s)**
- **Different populations:** TTFT excluded the 11 turns with no streamed model answer. Those are the fixed failure replies, which are fast (p50 7.8 s), and the 3 errors, whose "first text" was the `<tool_call>` tag. Latency included all 52 turns.
- **Same population:** over the 41 model-answered turns, TTFT p50 is 11.3 s and latency p50 is 14.1 s (S7).
- **Definition:** TTFT counts from the start of the turn, including all tool steps. It is "time to first answer character", not the server's prompt-processing time.
- The original summary's quantile interpolation differs slightly from `audit.py`'s nearest-rank: 9.73 s vs 10.46 s for all turns.

**7. Are the network classifications justified?**
- All 9 had `no_results` and no evidence, so "no evidence" was accurate. "Network" was not: the diagnostics show HTTP 200/202/429 responses from a provider pool where only one engine parses results (M4).
- The genuine sub-cause is "provider empty or blocked", which DDGS reports as "No results found". It is not a connectivity failure and not query quality: the same queries succeeded on retry.
- **Relabelled:** `retrieval`, with the cause from the diagnostics. 5 of the 9 baseline queries succeeded in at least one of 2 retries.

## Additional defects found

| ID | Defect | Effect |
|---|---|---|
| E1 | `expect_status` is never enforced. A pass happens whenever there are no other reasons (`bad-tls` passed with `transport_error` while expecting `tls_error`) | Expected-status checks are silent |
| E2 | `cited` for one-call turns defaults to `True` (`Reply.cited` default) | Ordinary turns look "cited"; harmless only because evidence turns are filtered |
| E3 | Protocol errors are all labelled `model`. The model behaviour is real, but the harness's uncontrolled termination (exception instead of reply) is a harness responsibility | Under-reports a harness robustness gap |
| E4 | No dependency tracking across turns | Parent failures are counted twice |
| E5 | Network statuses are taken at face value | `no_results` can't be told apart from a rate limit |
| E6 | Evidence support and factual accuracy are not measured | Grounding violations (`find-id-rfc404`) and factual errors (`mt-ms-founder`) score as pass or as not-cited only |

## Scoring changes (S1–S7, implemented in `audit.py`)

| | Change | Turns affected in this run |
|---|---|---|
| S1 | Fixed failure replies never satisfy content patterns, only `@limitation` | `search-id-node` |
| S2 | Word-boundary patterns for loose ones | none changed verdict |
| S3 | Dependency-blocked follow-ups | `mt-en-search-open#2` |
| S4 | Unreadable-by-construction targets: refusal without fetch accepted | `bad-dns-id` |
| S5 | Citation reported as presence, validity, support and accuracy; unvalidated follow-up markers aren't counted | 2 follow-ups; plus manual accuracy overrides `mt-ms-founder#1/#2`, `url-ms-wiki` |
| S6 | `network` → `retrieval` with a diagnosed cause | 10 turns |
| S7 | Latency and TTFT over the same population | metrics only |

## Corrected outcome (52 turns)

| Label | Original | Corrected |
|---|---|---|
| pass | 26 | 24 |
| retrieval (was network) | 9 | 10 |
| model: citation | 12 (inside "model") | 11 |
| model: answer or factual | — | 3 |
| model: protocol (M2) | 3 | 3 |
| dependency_blocked | — | 1 |
| harness | 0 | 0 |

Transitions:
- `search-id-node`: pass → retrieval.
- `mt-ms-founder#1` and `#2`: pass → model_answer (factual error).
- `bad-dns-id`: model → pass.
- `find-id-rfc404` is still a citation failure, with support marked "no".

## Limitations of this audit
- Support and accuracy judgments were made by one reviewer without blinding.
- Support was checked against the replayed evidence only for the 17 replayed turns. Other turns are marked `null`.
- Evidence and page content may differ between the baseline (14:48 UTC) and the replay (15:20 UTC). Replayed text matched the baseline wherever retrieval succeeded both times.
