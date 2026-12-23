# Raven research context

**Handoff after Stage 18 · 22 December 2026 · 740 reported local model calls**

The current question is how far a general-purpose harness can improve a small local model's ability to solve unfamiliar problems. Prioritize correctness and transfer during discovery. Keep measuring latency and memory on the target laptop so a promising result can later become a practical feature.

**Decision status** — Continue the investigation in small, agreed steps. Free reasoning with thinking off is the comparison baseline since Stage 12. Plan-to-Code and explicit state representation remain research candidates. Stage 15 showed that Raven's production path, which answers directly, does not yet use it. Stage 14 is frozen but was not run. No production rollout has been approved in this handoff.

## Evidence and continuity

This summary uses Aldi's stage reports as shared in conversation. The full local Markdown reports contain the questions, raw outputs, and grading details. Check those before reproducing results or changing a decision. If a summary conflicts with raw evidence, identify the discrepancy and preserve both records.

Both this file and [AGENTS.md](AGENTS.md) belong at the repository root. The report links below resolve from there. If a report is missing, check the original local checkout for untracked files before assuming the work was never done. Do not regenerate missing evidence.

**Historical prompts are incomplete.** Only the instruction prompts of Stages 1–3 are printed verbatim (Stage 2 reuses Stage 1). The reports for Stages 4–11 describe their instructions without quoting them. Stages 8 and 9 reuse the unprinted Stage 6 and 7 prompts. Those runs cannot be reproduced exactly from the reports. Treat any later reconstruction as a new prompt, never as the original record. From Stage 12 on, each stage stores its exact requests.

- **For the next planning discussion**, read Stages 15–18 first, then Stages 12 and 13.
- **For a Plan-to-Code prototype decision**, read Stages 5–9 and inspect the actual programs, especially S5, S8, H4, H6, and H8.
- **For execution fidelity**, read Stages 1–4. Use the execution output as the reference for simulation and the original answer key for task correctness.
- **For independent review**, give both agents the same primary reports and research question. Collect their judgments independently before comparing them.

## Working conditions

The target is a MacBook Air M2 with 16 GB unified memory. The reported baseline used local Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP depth 4, a 32,768-token context, thinking off, temperature 0, and seed 271828. Check the stage-specific prompts, output limits, and runtime before comparing runs. These settings describe the study, not mandatory product defaults.

GPT-6.3 Astra Medium supported both research coordination and implementation through Stage 11. From Stage 12, the workflow uses Claude Opus 5.6 as primary engineer and Astra Medium as an independent research partner and reviewer. These development agents are separate from Qwen, the local model under evaluation. Record any changes to the evaluator or scoring rubric.

## Experiment index

| Stage | Calls | Observed result | Interpretation limit |
|---|---:|---|---|
| [1 · Direct vs program](docs/research/understanding-vs-execution-v1/stage-1.md) | 16 | Direct 2/8, Python 7/8. Programs recovered 5/6 direct failures. | Cases were selected from prior V6 failures. |
| [2 · New problems](docs/research/understanding-vs-execution-v1/stage-2.md) | 16 | Direct 1/8, Python 5/8. Five recoveries and one regression. | G1 depended on system time. G4 lost a separator. |
| [3 · Mental execution](docs/research/understanding-vs-execution-v1/stage-3.md) | 8 | Qwen predicted 0/7 comparable Python results correctly. | G1 lacked recorded runtime state. Task score was 0/8. |
| [4 · Intermediate values](docs/research/understanding-vs-execution-v1/stage-4.md) | 7 | Recording variable values recovered G2 and G7. Fidelity reached 2/7. | G3 still failed despite correct initial rates. |
| [5 · Direct Python](docs/research/understanding-vs-execution-v1/stage-5.md) | 8 | On S1–S8, 6/8 ran, 2/8 procedures were correct, 3/8 answers matched. | S5 matched by accident. S7 and S8 had implementation errors. |
| [6 · Natural language plans](docs/research/understanding-vs-execution-v1/stage-6.md) | 8 | Same tasks. Review credited 7/8 plans, 6/8 also followed the numerical restriction. | S8 contained an inconsistency and revealed the answer. |
| [7 · Translate plans](docs/research/understanding-vs-execution-v1/stage-7.md) | 8 | All programs ran. Correct procedures rose from 2/8 to 7/8. Exact answers reached 6/8. | Excluding S8, procedures rose from 2/7 to 6/7. Median combined latency was 6.704 s vs 2.342 s direct. |
| [8 · New multistep tasks](docs/research/understanding-vs-execution-v1/stage-8.md) | 16 | H1–H8 produced 3/8 correct plans, 2/8 robust procedures, 5/8 numerical matches, 4/8 exact matches. | A stricter robustness check and different tasks limit comparison with Stage 7. Three plans hit the cap. |
| [9 · Planning budget](docs/research/understanding-vs-execution-v1/stage-9.md) | 3 | Raising the cap from 256 to 1,024 preserved all three original prefixes. H6 and H8 recovered. H3 stayed correct. | Planning only. H8 revealed the answer. Translation was not repeated. |
| [10 · Explicit states](docs/research/understanding-vs-execution-v1/stage-10.md) | 4 | Recovered H1, H2, H5. S1 still failed. H2 was cut off after stating the procedure. | Selected failures, changed prompt and budget, and all four calculated intermediate values against instructions. |
| [11 · Matched comparison](docs/research/understanding-vs-execution-v1/stage-11.md) | 8 | On J1–J4, standard planning scored 2/4 and explicit states 0/4. Three explicit responses hit 1,024 tokens. | Both arms allowed arithmetic. Equal caps did not yield equal output lengths. |
| [12 · Free reasoning and thinking](docs/research/understanding-vs-execution-v1/stage-12.md) | 32 | On S1–S8 and H1–H8, free reasoning scored 15/16 with thinking off and 10/16 with thinking on. Historical Plan-to-Code scored 12/16. | Previously analyzed tasks. All six thinking failures hit 4,096 tokens. Plan-to-Code had smaller caps and was not rerun. |
| [13 · Goal relevance and Python](docs/research/understanding-vs-execution-v1/stage-13.md) | 32 | On eight new tasks, free reasoning scored 6/8, goal-relevance instructions 7/8, Python functions 6/8, and both together 6/8. Procedures were correct in 5/8 for both Python arms. | Four tasks were solved by every arm. Six responses hit 4,096 tokens. One output per arm and task. |
| [14 · Voting](docs/research/understanding-vs-execution-v1/stage-14-protocol.md) | 0 | Protocol frozen, not run. Aldi asked to hold it. | — |
| [15 · Reason before answering](docs/research/understanding-vs-execution-v1/stage-15.md) | 43 | With Raven's own system prompt, reasoning before a marked final answer raised ten new short-answer questions from 1/10 to 9/10. It broke 1 of 10 controls and fixed 11 of 13 V6.0.1 failures. | New questions imitate Raven's failure types. Open chat, JSON, tools and multi-turn use were not tested. |
| [16 · When to reason](docs/research/understanding-vs-execution-v1/stage-16.md) | 64 | On 16 new questions, direct answers scored 9, always reasoning 15, brief reasoning 13, and letting the model decide 16. None broke a correct direct answer. | Half the questions were simple by design. One output per policy and question. |
| [17 · Integration](docs/research/understanding-vs-execution-v1/stage-17.md) | 198 | Inside Raven, both notes raised 44 affected V6 cases from 30 to 38. Always reasoning broke two. Letting the model decide broke one but missed the 3 s limit for first visible text in open chat (3.27 s). Neither qualified. | The panel was used in development. Eight open requests and four short conversations. |
| [18 · Scope](docs/research/understanding-vs-execution-v1/stage-18.md) | 269 | One scoped note scored 10/10 on unseen limited questions (Raven today 2/10) and 41/44 on the V6 cases, but reasoned on 13 of 14 open turns. A separate YES/NO question protected open chat and missed half of the limited turns. Neither qualified. | Ten unseen questions that resemble earlier failures. One broken case followed an instruction inside untrusted data. |

## What the evidence supports

1. **Separate planning, implementation, and execution.** Python can reliably execute a valid procedure while faithfully carrying out the wrong interpretation. S1 repeatedly exposed errors in the relationship between physical and reserved stock.
2. **Score the procedure and the answer separately.** H4 missed a boundary condition, H6 embedded an intermediate value, and H8 returned a constant. In H3 the numeric value was right while the exact format was wrong. A passing example alone is insufficient evidence for reusing a program.
3. **Track truncation separately from reasoning errors.** Stage 9 showed that additional output completed two previously cut-off plans. It does not establish that longer responses generally improve planning.
4. **Keep the deployment question open.** Different conditions produced a correct plan for each H case at least once. Selecting the best output after grading does not measure an automatic policy. No single pipeline demonstrated 8/8.

## Current decision after Stage 18

Raven keeps its current path. Reasoning itself worked well, but Qwen3.5-4B did not reliably choose when to use it under either design. Stop tuning automatic scope on this material for now.

The unapproved candidate is an explicit user choice, such as one command that asks Raven to work a question through. Ordinary chat would stay unchanged. Before any such mode ships, test it against instructions inside quoted or untrusted data: the scoped note obeyed one that Raven ignores today. Stage 18 results have not been independently reviewed.

## Earlier decision after Stage 17

Neither policy met every frozen condition, so neither is proposed for production. The gain on strictly formatted answers survived integration. Open chat did not benefit clearly: the model often wrote its full answer as hidden steps and shortened it after the marker, while the user waited.

The frozen rules point to scope. The unapproved candidate is one note that asks for marked, hidden work only when the request limits the form of the answer, and streams everything else as today. The model would still choose, without keyword lists. The known risk is skipped steps: four of the five model-decides failures other than XOR had none. Astra judged Stage 17 valid with corrections. The [Stage 18 draft protocol](docs/research/understanding-vs-execution-v1/stage-18-protocol.md) compares that single note with a separate YES/NO question, on the affected V6 cases and unseen limited, open and mixed requests. It has since been run.

## Earlier decision after Stage 16

Always reasoning and letting the model decide both met the frozen eligibility rules. The rules choose always reasoning, since the two took about the same time (3.1 and 3.0 s on average). Brief reasoning failed because it described steps without computing them. No policy proved more efficient than always reasoning.

After seeing the results, one observation favours testing both. With the always-reason instruction, three of four questions that quote a command have failed across Stages 15 and 16. The model-decides instruction answered both such questions in Stage 16. Astra judged Stage 16 valid with corrections. The [Stage 17 draft protocol](docs/research/understanding-vs-execution-v1/stage-17-protocol.md) tests both inside Raven through an isolated prototype: the affected V6 cases, open chat, several turns, and time to first visible text. It has since been run.

## Earlier decision after Stage 15

Raven V6.0.1 answers strictly formatted questions in a few tokens, with no room to work them out. Twelve of its 14 panel failures were replies of at most ten tokens. Asking the same model to reason first and mark its final answer fixed eight of ten unseen questions and broke none of them. One control broke, and there the model wrote no steps. Median time rose from 0.5 to 5.2 s.

Under the frozen rules, the next question is when Raven should reason, not whether reasoning helps on these tasks. Avoid keyword lists or per-category rules. The remaining errors were Indonesian schedule words read in the wrong direction and commands inside quoted text. Astra judged the results valid with corrections. The [Stage 16 draft protocol](docs/research/understanding-vs-execution-v1/stage-16-protocol.md) compares always reasoning, brief reasoning and letting the model decide. It has since been run.

## Earlier decision after Stage 13

No arm met the superiority rule frozen before inference, so free reasoning with thinking off stays the baseline. Goal-relevance instructions gained a net 1 of 16 paired comparisons against a threshold of 3. Python gained 0 of 8 in its only interpretable contrast. No large effect appeared on these tasks. A small one remains possible.

The remaining failures were a misjudged event (returned customer property counted as an ownership loss, a cancelled reservation treated as a lost server) or a response that kept rechecking a value it had already reached. Two programs returned the right answer with event quantities hardcoded and failed every variant. Check any reusable program on changed inputs.

**Unapproved candidate** — The [Stage 14 draft protocol](docs/research/understanding-vs-execution-v1/stage-14-protocol.md) tests whether a vote over five free-reasoning samples beats a single one on eight harder unseen tasks, with at most 48 calls. It has not been run. It adds inference but no prompt structure. The main objection is that errors may be correlated across samples, and sampling above temperature 0 is itself a new factor. Compare the vote with a single sample from the same distribution and with the temperature-0 baseline.

**Independent review** — Astra judged Stage 13 valid with corrections. The scores and the decision stood, and the corrections are in the report.

## Earlier decision after Stage 12

Free reasoning with thinking off solved every task that Plan-to-Code solved, plus S1, H2, and H5. It failed only H1, by subtracting reserved and damaged stock twice. Combining all three approaches also covers 15/16, so neither alternative added a case. The paired differences are small (3–0 and 5–0) and do not establish general superiority.

The correct value appeared within about 1,200 tokens in all 16 thinking responses, but six never committed to a final answer before the 4,096-token cap. An appearing value is not a final decision. The working hypothesis is difficulty finishing the response. The cause remains open, and these results are not evidence of worse reasoning. The answer-format instruction conflicted with wording inside some questions and may have contributed.

**Direction supported by the independent review** — Added complexity must show a measured capability gain over the simplest competitive baseline. Use free reasoning as the mandatory baseline on unseen, harder tasks. Keep code for reusable procedures and larger exact operations, which Stage 12 did not test. The S and H tasks are close to their ceiling and should not be the main test set again. [Astra's goal-relevance design](docs/research/understanding-vs-execution-v1/candidate-goal-relevance.md) is stored as the candidate confirmation stage. The [Stage 13 protocol](docs/research/understanding-vs-execution-v1/stage-13-protocol.md) built on it, added the free-reasoning baseline, and was approved and run. Astra's original 16-call design was not run separately.

## Earlier decision after Stage 11

At the same 1,024-token cap, standard planning used a median 389.5 output tokens and 7.324 s. Explicit states used 1,024 tokens and 15.327 s. Standard planning solved J3 and J4. Explicit states recovered no additional cases. Neither method added the new debt correctly in J1.

For J4, the final departure from Beta cannot change Alpha's non-certified count. Review whether the response had already established the requested quantity. Keep the original grade and report any alternative interpretation separately. Even crediting J4 would leave explicit states at 1/4.

**Open question** — How much of the explicit-state shortfall came from unfinished output? A compact format would test a different question about representation efficiency.

**Superseded candidate** — Aldi chose the Stage 12 baseline comparison instead of this proposal, which was not run. Identify the three capped Stage 11 responses from the raw records. Repeat only those explicit-state prompts with a 4,096-token ceiling, preserving everything else. Use three local calls, no retries, and no translation. Compare prefix identity, natural completion, pre-existing semantic errors, and recovered plans. If prefixes change, qualify attribution. If a response hits the new ceiling, report it as capped. This would test completion on selected cases only.

Before any new run, confirm the question, case IDs, call count, and scoring criteria. Afterward, report paired outcomes, limitations, and the next decision in Bahasa Indonesia. Stop for discussion.
