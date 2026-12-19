# Information Representation V1 follow-ups on Apple M2

**CONTINUE_RESEARCH.** Appending a quote of two cells helped the Federal Reserve reconstruction question on two of three phrasings. The benefit did not replicate on the European Central Bank table. Keep verified plain text as the research reference. The experiments ran against Raven revision `c8884d0` without a production change.

## Matched results

Each row compares three repeated phrasings of one calculable question and three of one unanswerable component question. The unit is the underlying question. The settings were Qwen3.5-4B Q4_K_M, llama.cpp b13041, Apple M2 CPU on macOS 27.2.1, four threads, 32,768 context, temperature zero, seed 271828, and a 512-token output limit. Reasoning, speculation, prompt caching, tools and history were off. These are 30 distinct generations. The six Federal Reserve quote controls were reused after matching prompt digests, token counts, checkpoint and runtime configuration. All 30 generations stopped normally.

| Comparison | Strict calculable passes | Grounded abstentions | Paired wins and losses | Input tokens, control → treatment | Extra input per call | Output tokens, control → treatment |
| --- | --- | --- | --- | --- | ---: | --- |
| Federal Reserve signed-difference note | 0/3 → 0/3 | 3/3 → 3/3 | 0 wins, 0 losses | 8,342 → 8,342 | 0 | 614 → 613 |
| Federal Reserve two-cell quote | 0/3 → 2/3 | 3/3 → 3/3 | 2 wins, 0 losses | 8,342 → 8,912 | 95 | 613 → 682 |
| ECB two-cell quote | 1/3 → 0/3 | 3/3 → 3/3 | 0 wins, 1 loss | 7,479 → 7,899 | 70 | 571 → 545 |

### Federal Reserve signed-difference note

Both conditions used the same C-repeat Table 1A. The only change was from “compares … with” to “equals … minus” in an equally long note in the same position. There was no strict gain. On wording 3 the model stated the direction correctly after the change, yet omitted −599 and did not try the inverse. The result left operand access and downstream reasoning unresolved for that reply. [Protocol](ir-direction-note-m2/rubric.md) · [All paired results](ir-direction-note-m2/results.json)

### Federal Reserve two-cell quote

The treatment appended the same excerpt for both questions after the unchanged signed-difference note. The excerpt repeats the row label, weekly average of 297,108 and change of −599 in millions of dollars. It supplies no inverse or result. The quote restored both operands on all three phrasings, up from one. On wording 1 the control already gave 297,707 with inconsistent verbal arithmetic, and the treatment made the operation coherent. On wording 2 the treatment also restored the missing average. Wording 3 gave the right number but retained conflicting verbal and numeric instructions. All three corporate bond replies withheld the standalone amount and grounded that decision in the pooled 86,974 million dollar category. [Frozen inputs](ir-operand-quote-m2/inputs.json) · [All paired results](ir-operand-quote-m2/results.json)

### ECB replication

The second publisher and complete Assets panel were selected before inference. In the 14 December 2001 statement, physical page 3 shows a balance of 134,001 million euros and a change of −5,000 for main refinancing operations. The 7 December statement independently confirms 139,001 million euros. Item 2.2 reports a pooled balance of 232,490 million euros and gives no separate external-loans amount. The two prompt conditions shared the table and signed-difference note. The treatment repeated just the two main-refinancing cells for both questions. [Source verification](ir-ecb-replication-m2/source.md) · [Frozen inputs](ir-ecb-replication-m2/inputs.json)

Both ECB conditions selected both operands on just one wording. That control calculated the prior balance, while its treatment declared it incalculable. Another treatment answer introduced 10 December as an unsupported comparison date. All three abstentions stayed correct. With one control pass, two wins were possible, so the predeclared ceiling criterion did not apply. [All paired results](ir-ecb-replication-m2/results.json)

## Decision and next check

The Federal Reserve effect is specific to one table in this run. The quote intervention changes repetition, proximity and token count together. Every contrast keeps the underlying evidence and its sequence fixed. C-repeat is a diagnostic scaffold with a previously measured cost of 648 input tokens per call on Table 1A. The new quote costs are measured on top of that scaffold. Both documents are public central-bank tables, with one generation per cell and one reviewer. The reviewer could recognize a reused reply or infer the condition from wording. [C-repeat measurements](../followup/positions.json)

**Deterministic computation audit · planned.** The predeclared trigger of two replies with correctly used signed inputs and a downstream failure did not fire in the Federal Reserve quote test. A future probe would hold evidence and correctly bound operands fixed, compare model computation with a deterministic signed calculation, and grade the grounding and final answer separately.

## Offline verification

The run folders preserve the exact submitted message lists and runtime settings in `inputs.json`. They also preserve the launchers, raw `generations.jsonl`, randomized `blind.json`, ratings frozen before joining, preflight token counts, and scored `results.json`. The Federal Reserve quote folder includes the key for its reused responses. `freeze.json` and `review-freeze.json` pin the original bytes. The launchers are execution records from the `benchmarks/document_understanding/runs/` layout at `c8884d0`.

The verification command runs from the repository root.

```sh
python3 -B benchmarks/document_understanding/representation/m2/verify.py
```

The check verifies the archive links, condition differences, attempt and token records, and recomputes all three scoring reports byte for byte. It reads the saved records without a model, runtime, network request or PDF download. The public source URLs and PDF digests are retained for separate source verification. The original study's offline checks remain in its [reproduction guide](../reproduce.md) and [follow-up guide](../followup/reproduce.md).
