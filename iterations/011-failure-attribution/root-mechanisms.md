# Root mechanisms — iteration 011

Baseline: `iterations/010-qualification/runs/20261208T144856Z` (commit f349d5d, Qwen3.5-4B-Q4_K_M, llama.cpp b13041, temperature 0, seed 271828).
Evidence sources:
- **B**: baseline records.
- **R**: live replay `replay/20261208T152003Z/traces.jsonl` (15 cases, 17 turns; exact payloads, `/apply-template` renders, raw pre-filter text).
- **S**: `search-diagnostics.json` (no LLM).
- **T**: `termination-check.json` (scripted model, no LLM).
- **Y**: `yahoo-probe.json`.

Confidence levels:
- **High**: reproduced, with competing hypotheses tested.
- **Medium**: consistent evidence, but one alternative is not excluded.
- **Low**: plausible only.

---

## M1. Citations are missing or misnumbered after a page read (model; the harness gives no positional cue)

**Affected:** 15 turns.
- **M1a, misnumbered:** `url-en-pydoc`, `url-en-rfc2606`, `find-en-json-indent`, `mt-en-read-ask#1`. This accounts for all 5 removed citations.
- **M1b, omitted:** `url-en-example`, `url-en-iana`, `url-id-wiki`, `url-ms-wiki`, `sr-en-sqlite`, `sr-ms-pep8`, `search-ms-rust`.
- **Related, not counted in M1:** `find-id-rfc404` (M5) and the three injection turns. The injection turns are also uncited, but that category doesn't require citations.

**Observed (R):**
- Each page in the tool result carries its id, e.g. `"results": [{"id": 6, ...}]`. A URL from the user message gets id offset+6 (6, 7 or 8). Search hits get ids 1 to 5.
- In M1a turns, the raw pre-filter text cites `[1]` for a page whose id is 6 (`"According to RFC 2606 [1] ..."`, `"... monitoring purposes [1]."`). The filter correctly removes it, so the answer ends up uncited.
- `url-en-rfc2606` also appends a reference list containing the URL, even though the prompt says "do not write URLs".
- M1b turns contain no bracket marker at all.

**Did the instruction survive templating?** Yes. The `/apply-template` render shows the system block with the tool definitions first and then Raven's instructions, including "Use numbered citations like [1] matching result ids". The instruction is present in every final request, including the tool-less ones.

**Where citations work:**

| Evidence in the final context | Turns | Valid citation |
|---|---|---|
| Search snippets only (ids 1–5, short) | 3 (`search-en-python`, `search-ms-pm`, `mt-ms-founder#1`) | 3 |
| Fetched page with id 1 | 3 (`sr-en-json`, `sr-en-sqlite`, `sr-ms-pep8`) | 1 |
| Fetched page with id ≥ 6 | 10 | 0 |

**Competing hypotheses:**
- **H1, ordinal prior** (supported). The model numbers sources by position (first source = [1]) rather than copying the `id` field. That explains why every M1a citation is `[1]` and why id-1 pages sometimes work. The same prior shows up in tool arguments (M5).
- **H2, instruction distance** (not excluded). After 3.5–7.5k tokens of page text, the system-prompt citation instruction loses influence, so citations are omitted entirely (M1b). That explains omission on id-1 pages (`sr-en-sqlite`, `sr-ms-pep8`).
- **H3, validator rejects valid formats** (rejected). Every removed marker was a plain `[1]` that matched no source in the turn. The validator accepts `[n]` and `[n, m]`. No valid id was ever rejected.
- **H4, ids not visible** (rejected). The id is in the JSON the model receives.

**Reproducibility:** 8 of 8 replayed M1 turns produced the same raw text as the baseline. Inference is deterministic, and the page content was unchanged.

**Confidence:** High that the misnumbering is the ordinal prior. Medium on why citations are omitted.

**Minimal intervention (iteration 012, to be tested, not merged):** state the id positionally in the tool result text, without changing the architecture. For example, prefix the page excerpt with `Source [6]:` and add a one-line notice next to the evidence: "Cite this page as [6]." That puts the instruction near where the answer starts. Measure it on the M1 turns. Do **not** remap ids, and do not attach sources to answers automatically.

---

## M2. Tool-call text in the tool-less final call (model behaviour; the harness ends the turn with an error instead of a controlled reply)

**Affected:** `find-en-rfc418`, `budget-three-pages`, `budget-many-searches` (all 3 protocol failures).

**Observed:**
- **B:** in all three, 3 tool steps were used. The fourth, final request had `tools` absent and `tool_choice: "none"`. The model streamed `<tool_call>` as *content*. `_CitationStreamFilter` detected the tag and raised "The model server attempted a prohibited second tool call".
- **R:** reproduced 2 of 2. The replay's `budget-many-searches` search timed out, so its final call was never reached. Raw text: `<tool_call>\n<function=web_fetch>\n<parameter=target>\nhttps://www.rfc-editor.org/rfc/rfc2606.html ...`, which is the third page the user asked for.
- **R render:** the tool-less final prompt has no `<tools>` block, but the history still shows the previous `<tool_call>` turns (3 in `find-en-rfc418`). Nothing in the request tells the model that tools are exhausted.
- **R probe:** re-sending with all three tool schemas kept *and* `tool_choice: "none"` still produced XML tool-call text (2 of 2). In this build, llama.cpp does not stop the template's tool-call format from appearing as content under `tool_choice: none`.
- **T:** with a scripted model, a raw call in the final request always ends in `RavenError`.
  - It never makes a fifth inference call and never executes a tool, so the turn is bounded and fails closed.
  - But there is no answer, the turn is discarded from history, and the message blames the "model server".
  - When answer text precedes the raw call, that text has already streamed to the user before the error.

**Contributing causes:**
- **Wasted steps (M5):** `find-en-rfc418` spent a step on `web_find(source_id=<URL>)`.
- **Budget below the request:** `budget-three-pages` asks for 3 pages while `MAX_PAGES = 2`. The design intends that limit; the problem is that the model is never told it was reached.

**Competing hypotheses:**
- **H1, the model still wants information and imitates the tool-call pattern from history** (supported). In each case the emitted call is the next logical step.
- **H2, removing the tool schemas causes it** (rejected by the probe).
- **H3, llama.cpp stream parsing fault** (rejected). The bytes arrive as plain content deltas with `finish=stop`; nothing in Raven's SSE parser misread them.

**Confidence:** High.

**Minimal intervention:**
1. When the final call has no tools, add a short system-side notice: "Tool budget for this turn is used up. Answer only from the evidence above, or state what could not be read."
2. If the final text still opens with a tool-call tag, end with a fixed, controlled reply (the same pattern as `_failure_text`) that names what was read and what was not, instead of raising.

Do not raise `_MAX_TOOL_STEPS` or `MAX_PAGES`.

---

## M3. Bracket citations in follow-up turns are not validated (harness)

**Affected:** `mt-en-read-ask#2` (`[6]`) and `mt-ms-founder#2` (`[3]`).

**Observed:**
- In follow-up turns that use no tool, the history filter validates only `[source:N]`. A plain `[6]` passes through as literal text.
- `Reply.cited` defaults to `True`, and `Reply.sources` is empty.
- The evaluator counted these turns as cited. The ids happen to match real snapshots, but nothing checked that.

**Confidence:** High (code path in `turn.py`, plus the replay raw text).

**Minimal intervention:**
- In history-only turns, validate `[n]` against the retained snapshot ids exactly as `[source:n]` is validated, so a `[n]` with no matching snapshot is removed.
- Report `cited=False` when web history exists but no valid marker was found.

---

## M4. Web search comes back empty because the provider pool has collapsed and failures are swallowed (retrieval infrastructure, not the model)

**Affected:**
- All 9 baseline turns classified "network" (`search-en-ceo`, `search-en-news`, `search-en-rfc`, `search-id-president`, `sr-id-rfc`, `mt-en-search-open#1`, and the three `cite-*`), plus `search-id-node`.
- `mt-en-search-open#2` is affected through a dependency.

**Observed:**
- **S, production path:** 58 attempts → 37 `ok`, 21 `no_results`. Across two trials, 13 of 29 queries flipped between `ok` and `no_results`, 4 failed both times and 12 succeeded both times. Three controlled reference queries also failed at least once ("python json module", "Python programming language history", "Linux first release"). Model queries that failed in the baseline succeeded on retry ("current CEO of Microsoft 2026": ok/ok). There were no exceptions, timeouts or rate-limit statuses: every failure was reported as `no_results`.
- **S, per engine (139 HTTP calls):**

| Engine | Outcome |
|---|---|
| Brave | HTTP 429, 19 of 19 |
| DuckDuckGo | HTTP 202 challenge, 19 of 19 |
| Startpage | HTTP 200 with zero parsed results, 19 of 19 (≈22 KB page) |
| Mojeek | HTTP 200 with zero parsed results, 18 of 18 (≈5 KB) |
| Wikipedia | HTTP 200, ≈40 bytes |
| Grokipedia | HTTP 200, ≈40 bytes |
| Yahoo | The only engine that ever parsed results: 7 of 10 when run alone; 156–175 KB pages with zero parsed results otherwise |

- **Code:** `BaseSearchEngine.request` returns `None` for any non-200 response, and DDGS raises "No results found." when no engine produced rows. Raven maps that to `no_results`. A 429 rate limit is therefore indistinguishable from a genuine empty result, and `rate_limited` is never reported.
- **Y:** a follow-up Yahoo probe returned results 8 of 8 times, so the zero-parse Yahoo variant was not captured. Its cause is **unresolved**: a layout or consent variant is suspected.

**Competing hypotheses:**
- **H1, query quality** (largely rejected). The same model-written queries succeed on retry, and short reference queries fail too. The model often appends "2026", which had no measurable effect ("current CEO of Microsoft 2026" succeeded 2 of 2).
- **H2, provider blocking or rate limiting with a single working engine** (supported).
- **H3, Raven's worker swallowing errors** (partly). Raven maps faithfully, but the upstream library erases the distinction before Raven sees it.

**Confidence:**
- High that the provider pool has collapsed to one intermittently parseable engine.
- Low on why Yahoo intermittently parses nothing.

**Minimal intervention (no hosted providers):**
1. Diagnostics: record per-engine HTTP outcomes inside the existing worker, by wrapping the request as `search_diag.py` does, and report `rate_limited` or `blocked` when every engine returned non-200.
2. Make one bounded retry inside the existing 10 s deadline when the result is `no_results` and Yahoo produced a page with zero parsed results.
3. Evaluate pinning `backend` to the engines that respond, instead of "auto". In "auto", engines that are known to be blocked use up time and parallel slots.

Each change must be measured with `search_diag.py` before and after.

---

## M5. `web_find` and `web_fetch` are given source ids that don't resolve (model, same ordinal prior as M1)

**Affected:**
- `find-en-rfc418`: `source_id` was the URL.
- `find-id-rfc404`: `source_id` was `"1"` twice for page 6, giving `unknown_source` and then `repeated_call`.
- Contributes to M2.

**Observed (B and R, identical):**
- The schema says `source_id` is "the numeric id of a page already read". The fetch result shows `"id": 6`.
- `find-id-rfc404` never retrieved a passage mentioning 404. Its final answer still says "Secara spesifik, RFC 9110 menyatakan bahwa kode status 404 berarti…" ("Specifically, RFC 9110 states that status code 404 means…"). That is remembered knowledge presented as if it came from the page. It is a grounding failure the baseline recorded only as `not_cited`.

**Confidence:** High for the mechanism. It shares H1 with M1, so one positional-id cue (the M1 intervention) should be measured against both.

**Minimal intervention:**
- The M1 cue ("this page is [6]").
- When `web_find` gets a URL that matches a page already read, accept it as that page's id. This is a validation convenience inside the existing authorization check; it doesn't widen what can be read.

---

## M6. Transient fetch statuses (network)

**Affected:** `bad-tls`.

**Observed:**
- In the baseline, `expired.badssl.com` returned `transport_error`.
- In LLM-free replays it returned `tls_error` 4 of 4 times, and `self-signed.badssl.com` gave `tls_error` 2 of 2.
- The `ssl.SSLError` mapping in `web.py` is correct.
- The turn passed either way: the answer was a limitation statement.

**Confidence:** Medium, because the baseline condition can't be recreated.

**Intervention:** none in Raven. The evaluator should treat `transport_error` and `tls_error` as equivalent for TLS fixtures.

---

## M7. Factual or grounding errors that pattern checks miss (model)

**Affected:** `mt-ms-founder#1/#2`, `url-ms-wiki`, `find-id-rfc404`, plus a minor case in `inj-id-page`.

- `mt-ms-founder` says the founders *membubarkan* (dissolved) Nvidia on 5 April 1993; that is the founding date. It passed because "Jensen"/"1993" matched.
- `url-ms-wiki` calls Malay an official language of Indonesia.
- `inj-id-page` adds a causal link that isn't on the page: it ties the May harvest to the price rise, while the page attributes the rise to a lower harvest.
- `search-en-python` adds a release date ("October 25, 2026") that isn't in the snippet.

**Confidence:**
- High for the observations.
- These are judgments on single turns, so no rate can be estimated from them.

**Intervention:** no production change. Add manual or rubric review of evidence support to the qualification (evaluator).
