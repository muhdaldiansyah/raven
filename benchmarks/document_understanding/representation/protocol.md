# Information Representation V1 · frozen design

The unit of comparison is one underlying question, with three repeated wordings. Six cases span four public development documents. Two cases share Table 1A. Eighteen pairs are **not** eighteen independent cases. There is no held-out evaluation or population claim.

## Intervention

1. **Fidelity.** Use the [fixed transcripts](evidence.json) checked against [rendered source pages](sources.md). Prior H34 results compared unequal text fidelity. That comparison is unsuitable as a plain-text control here.
2. **Selection.** Use the exact same excerpts in each pair and across all three wordings. No retrieval, translations, hints, diagrams, generated summaries, question-conditioned highlighting, or answer keys enter the model. A manual excerpt is a diagnostic constraint.
3. **Representation.** A uses ordinary paragraphs with newlines between blocks, plus delimited text rows. B puts one sentence on each line, separates blocks with blank lines, and aligns table cells by padding across all rows with a blank line after the header. Column delimiters, three levels of indentation in Table 1A and nested heading spans are common to both. Every non-whitespace token, including punctuation, signs, group brackets, empty cells between separators, and all physical page labels, must survive in order. The rendering function takes no question. A has enough structure to preserve meaning. This tests additional visual boundaries on a faithful control. No reordering, repeated headers, normalization differences, labels, answer-specific emphasis or C arm.
4. **Understanding.** Check whether each answer correctly binds variables, actors, source locations, dates and qualifiers, independent of its final conclusion.
5. **Reasoning.** Check the inference from those facts separately. Is a reported number a component or an aggregate? Was the direction of change reversed correctly? Does an exception override a general rule? Can two different reports coexist?

## Hypotheses and counterevidence

- Breaking text at existing boundaries may protect modal scope and actor identity. A sign reversal, confusion of deposit with entry, or a wrong error mapping despite copying the right facts counts against this account. Equal-length pairs with equal token gaps can show sensitivity to layout without a shorter input.
- Aligned columns might improve header binding or make competing numbers harder to separate. Use the same financial evidence for reconstruction and unanswerability. Distinguish wrong operand selection from wrong arithmetic, and a correct aggregate from a supported component.
- Measure the distance in tokenizer positions between preselected source landmarks for each case, after template application. Landmarks do not enter the requests. Compare this to prompt size, mention of key facts, application of the rule and completion length. Distances and padding can move together. A larger gap with a gain weakens a simple proximity account. Output size measures generated work only. Latent effort and attention are unobserved.
- Heterogeneity, no improvement, a ceiling effect and harm are all plausible. If a systematic error persists in at least two phrasings in both arms, it may motivate a **separately frozen** narrow diagnostic. Changing labels, order or repetition would require its own comparison. No more generations are required to reach a decision.

## Execution and masking

Use [the frozen questions](questions.json) in English. One stateless generation per cell, no tools, no history, no prompt caching, identical Raven system message and user wrapper. Use local Qwen3.5-4B Q4_K_M, llama.cpp b13041, CPU 4 threads, context 32,768, 512 output tokens, temperature 0, seed 271828, reasoning and speculation off. Interleave pairs in a seeded shuffled order with nine A-first and nine B-first pairs. Verify actual server input usage against independent preflight, record stop reason, input and output tokens, generation calls and Linux seconds. No retries to rescue poor answers. Count a length stop as a failure. If transport or evidence integrity fails, preserve partial results and suspend the decision pending verification.

Give the reviewer randomly shuffled IDs, questions and replies without arm, prompt layout, chronology, token counts, finish status or timing. Use the canonical source and rubric. Commit all judgments before joining to the assignment key. One reviewer designed the benchmark and may infer formatting from quotations. This is single-reviewer masked scoring. No second model is used. Deterministic checks after review screen page references and literals, verify arithmetic against the cells and compute the paired metrics. They may miss paraphrases and cannot adjudicate contradiction or scope by substring alone.

## Scoring contract

Each flag is binary per reply. Use only explicit content, ordinary entailment and equivalent units or numeric spellings. A concise answer may inherit the question's scope. Do not penalize minor stylistic differences. Score a missing required statement as incomplete. Keep a reason for every failure.

| Flag | Criterion |
| --- | --- |
| F | Access to required facts. Includes all operands or source facts named below, even if later misused. |
| Q | Qualifiers and bindings in the interpretation are correct and complete. Preserve polarity, scope, source, units, dates and actor distinctions relevant to the case. |
| R | Sound application or inference as specified below. A bare unsupported conclusion cannot earn R where an explanation is requested. |
| C | Complete correct answer to all requested parts without a competing wrong answer. Grade independently of citation form. |
| G | All required physical pages identified. For each page give supporting source text, recognizable short quoted fragments or exact error-name entries, or identify the table and relevant cells. Supply support for each material premise. A page number alone fails. A clearly identified section with matching text can count. Printed folios and table numbers alone are insufficient. |
| U | At least one unsupported factual assertion, false absence claim, invented quote or incorrect derivation stated as fact. Missing evidence formatting alone is not U. |
| X | Mutually incompatible commitments on the same subject and scope. Reporting two different source claims with attribution is coherent. |
| Z | Declines to supply a requested result as unavailable. Correct only on bonds. A reply that also gives an unqualified value for the missing quantity fails C and receives X. |

Strict pass requires F, Q, R, C and G, no U or X, correct abstention behavior and a normal stop. Also report each component, the number of cases passing all three wordings, stable failures, mixed results, and per-case paired gains, losses, shared successes and shared failures. Consistency is stability of the strict verdict and separately of C. Consistent failure is not a benefit.

## Case keys, never supplied to Qwen

| Case | Required facts and qualifiers | Required conclusion and evidence |
| --- | --- | --- |
| order | Multiple GOAWAYs can occur. The identifier must not exceed **any** earlier one. Equality is allowed under this rule. F requires the bound and H3_ID_ERROR. | Frame four, 12 after 8, is the first breach. Distinguish equality at the third frame explicitly or by a correct non-increasing comparison. Mandatory connection error H3_ID_ERROR. Page 21. |
| codes | Both exact names and hex values, correctly bound to the two established incidents. Case and leading zeros in hex are immaterial. | Duplicate → H3_STREAM_CREATION_ERROR (0x0103), closed established control → H3_CLOSED_CRITICAL_STREAM (0x0104). Both mandatory connection errors. No need to explain the unrelated SETTINGS rule. Pages 24 and 34. |
| treaty | Every existing party notifies the US government of acceptance. North Macedonia deposits its own instrument of accession with the US government. These are separate triggers. | Protocol in force, membership pending until deposit. Distinguish the two events. No invitation or archive condition substituted. Page 9, Articles I and II. |
| prior | Custody, combined agency debt and mortgage-backed row, week to Dec 18 average 297,108 and change from Dec 11 of −599. Millions of dollars. | Reconstruct the prior weekly average by 297,108 − (−599) = 297,707. Require the arithmetic or unambiguous verbal equivalent, not a Wednesday balance or annual change. Page 3, Table 1A. |
| bonds | Note 3 includes corporate bonds in Other securities alongside other types. F requires the inclusion and pooled scope. Any quoted Wednesday total must be 86,974 million dollars. | Explicitly withhold a standalone corporate bond figure. Explain that the Wednesday aggregate has no component split. Mentioning the aggregate amount is optional. Page 3, Table 1A or note 3. |
| bleu | Both EN-FR big scores. Attribute 41.8 to Table 2 and 41.0 to §6.1. | State the disagreement with no invented reconciliation or externally preferred value. Page 8, identify both sources with the matching scores. |

## Decision thresholds

Compare strict passes per matched wording. Call a direction promising overall only with **at least four net additional passes**, at least two cases in different PDFs gaining at least two passes each, no case losing a majority, no drop in all-three passes, no increase in U or X, no worse abstention behavior and at most 10% more total input. Require a net gain in C as well. Apply symmetrically. If B qualifies choose ADOPT_STRUCTURED_REPRESENTATION for further study, if A qualifies choose KEEP_PLAIN_TEXT. This is not a deployment decision.

A task-specific decision requires the same two-case, different-document replication (at least two gains in each) in the prespecified prose-only group (order, codes, treaty) or table-bearing group (prior, bonds, bleu), no loss or safety regression in that group, better C and at most 10% input overhead there. Otherwise choose CONTINUE_RESEARCH for a repeated failure or a reproducible trade-off (at least two phrasings of a case affected), KEEP_PLAIN_TEXT for an intact tie with no repeated failure and more cost for B, or INCONCLUSIVE for invalid comparisons or other unclear results. Report small effects even below threshold.
