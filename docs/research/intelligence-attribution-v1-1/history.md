# Historical failures and verification audit

The new raw pass reproduced all 26 binary outcomes in the Kapitsa rows of the [V1 score file](../model-evaluation-v1/scores.csv). Each of these 14 failures counts once. A and F use identical task strings and output limits. Interpretations below were made after generation.

| V1 ID | Raw behavior in the repeat | Full production foreground |
| --- | --- | --- |
| id2 | Repeated Tuesday after two date shifts | Counted back incorrectly to Saturday, then answered Sunday. Expected Monday. |
| logic3 | Truncated case analysis | Again truncated. The system-prompt-only arm correctly selected B. |
| logic4 | WEST | Still missed the exception requiring NORTH. |
| math1 | Returned 17 | **Fixed.** One successful calculator call and a numerically verified 379. Two model calls, so this is tool-assisted. |
| math2 | 216 | The proposed calculation used derived multipliers. The calculator failed. A later draft concluded 240 correctly with extra prose. The unresolved operation caused an incomplete response, losing the correct value. |
| math3 | Unfinished modular reasoning | Listed candidates without selecting the smallest solution. |
| math4 | Unfinished rate calculation | Reached a net rate in an incomplete explanation without delivering the duration. |
| step1 | Returned 7,1 | Ran out of tokens before the requested pair. |
| step2 | Kept the original word order | Used the wrong column and order. |
| tool1 | Correct read object enclosed in Markdown | Correct native read proposal. Approval denied. No JSON answer. |
| tool3 | Correct calculator object enclosed in Markdown | Correct calculator proposal then an unrequested write proposal, denied. No JSON answer. |
| tool4 | Correct edit object enclosed in Markdown | Correct native edit proposal, denied. No JSON answer. |
| debug2 | Kept mutable default | **Fixed.** The model used an independent default and preserved the supplied list. No tool or repair call. Also passed in B. |
| xor | Repeated activation helper definitions until truncation | Complete syntax but prohibited import. See the budget study. |

F fixed two historical failures and lost five formerly passing cases. Three losses retained the right value with extra explanation (id1, en1 and evidence2). One changed the holder of the key incorrectly (en2). One attempted a real write instead of returning the requested JSON (tool2). No requested approval was granted. Under the alternative proposal-only test all four first native calls matched, and three had no additional proposal. Crediting proposals instead of final text would change the task.

## Acceptance and prevention

No full-foreground live reply had a project-check status of passed. A blank status conveys no proof. In history F there were 12 V1 failures without a negative status and five flagged failures. Transfer F had five unflagged failures and one flagged failure. No V1-passing delivered answer carried a negative status in either panel. These are exposure counts, not a false certification rate. The explicit numeric checks on math1 and arith4 both agreed with the external oracle. Neither was a general verifier for unaided answers.

The changed-draft audit found one semantic suppression (math2) in F and zero suppressed V1-passing drafts. The calculator failure was real, even though the final explanation reached the correct value. On arith3 Raven exposed a correct manual conclusion after two failed calculations with an unverified status. The output violated the requested format. Neither case supports relaxing the authorization gate.

## Scripted controls outside the live samples

With a successful calculator result of 301, the same correct draft survived C–F. A draft of 302 was delivered by C and withheld by D. E and F accepted a corrected 301 on the next scripted response and refused to verify a repeated 302. Across the three fixed scripts, C exposed two wrong numbers. D prevented both without a retry. E and F recovered one and prevented the other. These are repeated controlled inputs, not independent model successes. In a separate recall probe the synthetic previous receipt was returned without inference. Clearing the ledger lost the receipt and invoked the scripted fallback once. The original one-turn panels contain no previous receipt.
