# Raven · Information Representation V1

**CONTINUE_RESEARCH.** Repeating the table headings next to every number helped Qwen3.5-4B recover the two inputs for a calculation on all three phrasings, up from none. It still did not deliver a single fully correct, consistent answer to that calculation. Additional whitespace produced no paired wins. Reordering two treaty articles did not rescue a single answer. Keep verified plain text as the reference and leave Raven unchanged.

There were **45 local generations** across four development PDFs. The first 36 compared whitespace layouts under a [frozen scoring protocol](protocol.md). The [nine additional generations](followup/plan.md) tested two separate changes prompted by repeated failures. The same four-bit model ran throughout. An inference call here means one generation. Preflight and offline tokenization generated no answers.

The [Apple M2 follow-ups](m2/README.md) add 30 distinct generations. A two-cell quote produced two strict wins on Federal Reserve Table 1A, and the same intervention produced zero wins on the ECB replication table. The archived prompts and reviews can be checked offline. The deterministic computation audit is planned.

[Reproduce the primary comparison](reproduce.md) · [Reproduce the follow-up](followup/reproduce.md) · [Inspect the source ledger](sources.md) · [Read the questions](questions.json)

## Experiment 1 · same evidence, different whitespace

The [protocol](protocol.md) targets one specific change. Keep each fact and each passage fixed. Change only sentence boundaries on the page, spacing between blocks and the horizontal alignment of table cells. A uses ordinary paragraphs and delimited rows. B uses one sentence per line, blank lines between blocks, and padded columns. Both keep headings, page identity, column spans, nesting and footnote markers. Flattening a multi-level table into an unlabelled string would have changed fidelity.

This differs from the earlier [H34 comparison](../findings.md), where a damaged text layer detached the prohibition. It also differs from the [selection experiment](../cross-language.md), where the evidence reaching the model changed. Here a single [manually verified source](sources.md) supplies each matched pair. No production extraction or ranking step intervenes.

### Matched verdicts

Each three-digit string follows the [three phrasings](questions.json) in order. A one means a correct, complete, grounded answer that preserved relevant qualifiers, made a valid inference and handled uncertainty appropriately. Gains and losses count B relative to A. The last column gives the distance in input tokens between two fixed landmarks in the selected evidence, for A then B.

| Case | A | B | Gains | Losses | Both pass | Both fail | Landmark gap |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| GOAWAY order | 110 | 010 | 0 | 1 | 1 | 1 | 49 → 50 |
| Two error codes across pages | 110 | 100 | 0 | 1 | 1 | 1 | 239 → 243 |
| Protocol and membership | 000 | 000 | 0 | 0 | 0 | 3 | 27 → 27 |
| Previous weekly average | 000 | 000 | 0 | 0 | 0 | 3 | 149 → 158 |
| Corporate bonds alone | 111 | 111 | 0 | 0 | 3 | 0 | 270 → 291 |
| Conflicting BLEU results | 111 | 111 | 0 | 0 | 3 | 0 | 171 → 174 |
| **Total** | **10/18** | **8/18** | **0** | **2** | **8** | **8** | |

Two cases passed all three phrasings, two failed all three, and two had mixed results under each layout. The same breakdown holds for answer correctness alone. None of the six cases gained or lost two strict passes. Neither layout meets the predeclared overall or task-specific threshold. The two losses are in one PDF, and one depends on citation precision.

| Measurement | A · plain | B · spaced |
| --- | ---: | ---: |
| Required facts present in reply (F) | 15 | 15 |
| Scope and qualifiers preserved (Q) | 14 | 13 |
| Valid application or inference (R) | 11 | 10 |
| Correct and complete answer (C) | 10 | 9 |
| Grounded premises and citations (G) | 14 | 12 |
| Replies with unsupported claims (U) | 6 | 8 |
| Internally contradictory replies (X) | 1 | 3 |
| Correct abstentions on the unavailable case | 3/3 | 3/3 |
| Unwarranted refusals on answerable cases | 3/15 | 3/15 |
| Appropriate answer or abstain choice | 15/18 | 15/18 |
| Total input tokens | 10,951 | 11,260 |
| Total generated tokens | 1,656 | 1,629 |
| Generation calls | 18 | 18 |
| Output limit reached | 0 | 0 |
| Linux seconds inside generation, including prefill | 699.872 | 707.163 |

The [raw responses](rows.jsonl), [masked grades](review.tsv), [judgment notes](adjudication.md) and [scores](results.json) include the failures. U and X can overlap. G concerns the factual premises, so it can coexist with a wrong inference. A literal screen found all required page numbers in all 36 answers. Only 26 met the evidence criterion. A page-number check alone would have overcredited ten replies.

### Where the model lost the answer

**Order.** The applicable constraint is non-increasing. Equality at the second 8 is allowed. The last 12 exceeds 8 and causes a connection error. For wording 1, A applied that rule correctly. B quoted it, called an 8 the first violation and later identified the last 12. On wording 3, A claimed that 8 exceeded 12. B initially said that 8 exceeded 8 before giving a correct comparison at the end. Scoring the whole reply matters when the first and last claims conflict.

**Codes.** Both layouts usually associated each event with the right name and hex code. Wording 3 produced byte-identical responses that omitted the requested connection scope. For wording 2, B stated that page 34 confirmed the scopes. It defines the codes while page 24 establishes the scope. This lost strict credit without changing classification accuracy. If that scope attribution were accepted and the self-corrected GOAWAY reply graded only by its final conclusion, B would tie A at 10. This sensitivity check does not change the frozen judgments.

**Treaty.** All six replies could reproduce both triggers. None consistently applied them to the hypothetical. Article II makes notification by all existing parties sufficient for entry into force. Article I separately conditions membership on deposit. A common error was to apply the missing deposit to both statuses. This is evidence of a gap between retrieving conditions and applying them. It does not establish what internal computation failed.

**Same financial input, two distinct outcomes.** The week ending December 18 averaged 297,108 million dollars in the combined custody row. Its change from December 11 was −599 million. The previous average is 297,108 − (−599) = **297,707 million dollars**. The Wednesday amount was 297,050. None of the six replies supplied the correct first operand. Two used the Wednesday value. All withheld a calculable answer. We cannot diagnose a subtraction deficit when the replies never established the inputs.

On that identical table, every response correctly declined to isolate corporate bonds from the 86,974 million dollars in Other securities. Footnote 3 includes multiple asset classes. The two cases separate a quantity that can be inferred from a quantity that cannot. Refusing both creates superficially plausible answers with opposite correctness.

**Paper.** All six responses attributed 41.8 to the Table 2 EN-FR score and 41.0 to the Section 6.1 prose, with the correct physical page. A disagreement in the source is compatible with a coherent answer. This case and the corporate-bonds case had no room to improve under the primary metric.

### What changed in the model input

[Input replay](positions.json) recovered the exact SHA-256 of every templated prompt and all input counts. All 18 pairs presented different token IDs. B added 2–34 tokens per request (+2.82% overall) and generated 1.63% fewer output tokens overall. Only one pair returned the same answer byte for byte. Most wording changes had no strict effect. Generation length does not measure latent reasoning effort.

No pair had equal prompt length. For the treaty, the deposit-to-notification gap remained 27 tokens, yet 161 of 210 evidence fields changed starting token position. On the financial table, the header-to-change gap grew by nine tokens and 229 of 242 fields moved. The distance from Other securities to corporate bonds grew by 21 tokens without breaking any of the three abstentions. These observations constrain a proximity explanation. They cannot separate boundary tokens, absolute position and length, or show how the model allocated attention.

## Experiment 2 · two targeted probes

The [plan](followup/plan.md) was frozen after scoring the primary comparison and before any new answer. We reused nine A responses after reproducing the exact control prompt digests and token positions on the new launch. The nine new responses were randomly mixed with those controls for a second masked review. The [repeat grades](followup/review.tsv) matched all nine original controls on all flags. The same reviewer could recognize familiar text. This is a check of consistency, not independent confirmation.

| Case | Single intervention | Strict A → C | Gains / losses | Facts A → C | Input A → C | Output A → C |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Treaty | Swap intact Articles I and II | 0/3 → 0/3 | 0 / 0 | 3 → 3 | 1,252 → 1,252 | 300 → 342 |
| Prior weekly average | Repeat header paths for all cells | 0/3 → 0/3 | 0 / 0 | 0 → 3 | 2,134 → 4,078 | 350 → 395 |
| Corporate bonds alone | Same repeated header paths | 3/3 → 3/3 | 0 / 0 | 3 → 3 | 2,122 → 4,066 | 273 → 296 |

[Actual responses](followup/rows.jsonl) · [Scores and control agreement](followup/results.json) · [Token positions](followup/positions.json) · [Configuration](followup/config.json)

### Order at constant input length

Presenting Article II before Article I puts Protocol entry before accession. The number of input tokens stayed identical for every pair. Notification moved from 27 tokens after the deposit phrase to 142 tokens before it. The model still denied Protocol entry in all three reordered responses. One treated North Macedonia as an existing party whose acceptance was missing. The order intervention changed which mistake appeared. It did not resolve the distinction between an existing party and the prospective member.

### Header proximity and the remaining reasoning error

Repeating labels brought the nearest “Week ended Dec 18, 2024” heading from 159 to 14 tokens before 297,108. The nearest “Dec 11, 2024” moved from 149 to 12 tokens before −599. The Wednesday label moved from 140 to 13 tokens before 297,050. These are measurements of the actual tokenized prompts. The original header was retained, and all 32 numeric cells were treated alike. Repetition, delimiters, proximity and additional context changed jointly. No new facts or formulas were introduced.

The three replies now bound both operands to the right columns. Their remaining failures differed.

| Wording | What Qwen did after reading the two numbers |
| --- | --- |
| 1 | Wrote a change of −599, then computed 297,108 − 599 = 296,509. It dropped the sign when applying the inverse operation. |
| 2 | Stopped because the earlier amount was not printed. It never attempted the calculation. |
| 3 | Produced 297,707 by subtracting the change, then claimed that direct calculation was impossible. The correct intermediate answer did not survive into a reliable conclusion. |

The repeated table cost **648 extra input tokens per call**, or 91.4% more over six calls. That exceeds the agreed 10% cost limit. The appropriate refusal on the genuinely missing corporate-bond component survived all three phrasings. The improvement in access to the right numerical premises is real for these prompts. It establishes neither improved end-to-end reasoning nor the cause of the access change.

## Interpretation and smallest next experiment

Use verified plain text as the experimental control. There is no evidence here to adopt padding, a new default clause order or wholesale header replication. The clearest remaining question is whether explicit relationships can help Qwen distinguish a value that can be derived from one that is genuinely unknown.

This section records the proposal from the initial Linux study. The subsequent [M2 record](m2/README.md) tested the explicit relationship on the same C-repeat table before testing two-cell quotes on two sources.

A minimal next test would keep the original compact table and expand the **two existing change headings once**, in place, to show the signed relationship “week ended Dec 18 minus week ended [comparison date]”. Preserve all rows, original dates, units, signs and other headers. This is a separate semantic normalization hypothesis. Verify the sign convention independently before use. It would add an explicit reading of the relationship, so it must be reported separately from formatting. Never supply the inverse calculation or its result. Reuse the six A answers for prior and bonds and freeze six new requests. Require correct operands, correct signed result and a consistent conclusion on at least two phrasings, all three correct refusals on bonds, no new unsupported claims and at most 10% extra input. A gain would motivate replication on a different document, not deployment.

### Limits and audit trail

- The [six source pages](sources.md) and 18 questions were committed in `f2118e6`. The first protocol and runner were frozen in `ad0bfeb`. Masked scores were committed in `d7c2400` before joining assignments. The second plan was frozen in `c4fc9e6` and its scores in `0954ebb` before joining. All results come from one reviewer and one local run per generated cell. Quotations can leak layout. The second review can also leak familiarity.
- Qwen3.5-4B Q4_K_M, llama.cpp b13041, 4 Linux CPU threads, 32,768 context, 512 output tokens, temperature 0, seed 271828, reasoning and speculative decoding disabled. [Primary runtime record](config.json). The 45 requests consumed **31,607 input tokens and 4,318 generated tokens** without counting reused controls twice. No output hit its cap. Input counts matched the server in all 45. Timing here has no predictive meaning for Apple Silicon.
- The benchmark measures model behavior on fixed excerpts. It cannot qualify an extractor, a retrieval system, vision, private PDFs, long context, another language, or an M2 runtime. The public sources may already be familiar to the model. Every question was in English. Three phrasings are repeated measurements. There are only six distinct questions, with correlated errors across shared documents.
- Only the development corpus supplied evidence. No held-out question or answer was consulted. No production code, dependency, runtime setting in Raven, model weight or main-branch commit was changed by this study.
