# Indonesian questions over English PDFs · development experiment 3

**CONTINUE_RESEARCH.** Selective translation passed the development page-coverage and input-cost targets. The plan required at least 19/20 complete sets of reference pages, no losses, and at most 10% extra input. The new method made the relevant passages available to Qwen in all four targeted comparisons. The primary answer target was missed because two replies denied facts that they had just correctly cited.

## Selection over forty phrasings

The [selection records](indonesian-coverage.json) compare the original automatic text search with a search using Qwen's English rewrite only when lexical overlap is weak. A hit means all reference pages were present and none of the required pages were withheld. This does not establish that the question was answered or that a diagram on a selected page was legible. The scans were excluded.

| Measure | Existing 20 Indonesian questions | 20 new Indonesian phrasings |
| --- | ---: | ---: |
| Control reference sets covered | 16 | 15 |
| Candidate reference sets covered | 20 | 17 |
| Gains / losses | 4 / 0 | 2 / 0 |
| Translation attempts / accepted | 6 / 5 | 7 / 5 |
| Control input tokens | 38,518 | 38,668 |
| Candidate answer prompt tokens | 38,848 | 40,469 |
| Translation input / generated tokens | 586 / 127 | 692 / 144 |
| Candidate combined input tokens | 39,434 (+2.38%) | 41,161 (+6.45%) |
| Time in translation calls | 47.54 s | 55.02 s |

All twenty original control selections and counts matched the earlier [reference run](structure-results.json). The independent probe reproduced all four primary rewrites and input counts. Rejected calls are included in the costs. On the original set, the translation for FR1 added no distinctive word, so the original ranking was retained.

The [second set](indonesian-check.tsv) was committed at `8199679`, before implementing the query changes and before running this selection check. Both sets use the same five public documents. The second set gained JS1 and FR3. Three misses illustrate why translation remains experimental.

| Miss | Observed behavior | Next check |
| --- | --- | --- |
| NA3 | The model returned an imperative sentence instead of a question. The format guard rejected it. | Compare a constrained output format with plain text on fresh phrasings. |
| JS4 | The Indonesian wording ended in “atau tidak?” and the English yes/no translation omitted an explicit negative. The negation check rejected it. | Distinguish a yes/no alternative from a negated factual condition without weakening safeguards on prohibitions. |
| H32 | A matching technical word was sufficient to skip rewriting. The pages contained the rule but missed the hexadecimal definition. | Measure whether unresolved identifiers should trigger a second lookup even when one term matches. |

No rules were tuned to these new phrasings. These counts are a development sensitivity check. No held-out model output was generated.

## Paired live answers

The control and candidate saw the same four Indonesian questions with English source files. The control is the previous development selector without translation. Both use structured text. These were the four previously identified retrieval misses. Passing requires a complete answer supported by the PDF, an accurate physical-page citation, and no material contradiction. This is stricter than checking for a correct number somewhere in an answer.

| Question | Control → candidate pages | Control → candidate time | Result after reformulation |
| --- | --- | --- | --- |
| NA3 · two letter dates | 1, 2, 5 → 1, 3, 5 | 110.71 → 112.83 s | Fail. Correct dates and citations, contradicted by a refusal. |
| JS1 · JSON member rules | 1, 3, 5 → 1, 5, 11 | 83.25 → 85.90 s | Pass. Correct both ways and distinguished physical page 11 from printed page 3. |
| FR3 · assets less liabilities | 1, 2, 5 → 5, 6, 7 | 178.72 → 141.56 s | Pass. Cited the inputs on pages 6 and 7, subtracted correctly and verified the result against total capital. |
| FR4 · mortgage-backed securities | 1, 2, 3 → 1, 4, 5 | 163.22 → 159.09 s | Fail. Found the amount and Table 3, then denied that the requested supplement established it. |

The [paired outputs](indonesian-pairs.json) record the full answers, actual rewrites, source-line checks and generation costs. The exact passages from the earlier development anchors were all present in the four new answer requests. No control contained all its specified passages. The outcome improved from 0/4 to 2/4 fully grounded answers. Two correct yet contradictory responses still fail the target of at least 3/4. No new unsupported material conclusion was evident in manual review. Both failed candidates still made unsupported absence claims.

Across four turns, including the extra calls, elapsed time changed from 535.90 to 499.39 seconds (6.8% lower). The rewrites cost 32.65 seconds. Combined input tokens increased from 8,612 to 8,813 and output tokens decreased from 1,056 to 968. Two individual turns slowed down. This satisfies the pilot time budget of at most 125% of control time. A single observation per case cannot establish a typical speedup.

### What the response logs reveal

- **NA3.** The Department of State letter is dated March 14, 2019 on physical page 5. The President's letter is dated April 29 on page 3. Both responses stated the dates and claimed the dates were unavailable. The candidate had both letters but looked for a separate submission event the user never requested. The translation also rendered “Departemen Luar Negeri” as “Department of Foreign Affairs”, which differs from the US institution's name in the document.
- **JS1.** The control attributed introductory prose to page 3, a contents page. It first denied that the rules were established and then suggested the right conclusions. The candidate selected section 6 on page 11, correctly explaining that JSON imposes neither name uniqueness nor ordering significance. Its translation compressed two questions into an ambiguous single one. Keeping the original Indonesian question for answering matters.
- **FR3.** The control incorrectly generalized from three partial pages to the whole PDF. The candidate reported 6,889,332 minus 6,845,380 = 43,952 million dollars, also listed as total capital.
- **FR4.** In Table 1 the week average is 2,248,862 million dollars. The Wednesday value for December 18 is 2,248,787 million, independently reported by Table 3 on page 5. Using the wrong column changed the answer by 75 million dollars. The translation dropped the mortgage qualifier. The selected evidence still contained the right row. The candidate misstated what “supplement” meant even while citing its title. Selection, translation fidelity and answer consistency need separate checks.

## Separate diagnostic · answering in Indonesian

After reviewing the four pairs, we reran the two contradictory answers with `--indonesian-answer`. The [follow-up answers](indonesian-answer-check.json) include the old and new instructions, evidence hashes and stopping reasons. The [audit](pair_audit.py) verifies the original questions, system messages, translations, selected pages, byte-identical evidence and generation settings. Each server launch has its own temporary model alias. The checkpoint digest and runtime match across launches.

The new instruction requests a direct answer for each part, a physical page and a short quotation in the original language. It asks the model to narrow any uncertainty to the unsupported part. Both language and wording changed, so this comparison cannot isolate the effect of language alone.

| Case | Outcome | Time including rewrite |
| --- | --- | ---: |
| NA3 | Pass. Qwen cited March 14, 2019 on page 5 and April 29, 2019 on page 3 with both headers and no denial. | 104.22 s |
| FR4 | Fail. Qwen denied that the amount was available, then offered the Wednesday figure and the weekly average as alternatives. It cited Table 3 as page 3 even though the page label says 5. It reached the 512-token limit mid-sentence. | 233.79 s |

The contradiction in FR4 appeared before truncation. Increasing the output budget alone would leave that error in the answer. These two cases were selected after seeing the results. The primary score remains 2/4.

## Separate diagnostic · one human-selected page

For FR4, we restored the primary answer instruction and manually selected physical page 5. The [single-page reply](indonesian-manual-check.json) used the same question, system instruction, decoding settings and page 5 text as the automatic candidate. Removing pages 1 and 4 reduced the answer input from 2,868 to 749 tokens (74%). This run took 77.68 s, excluded any human selection time, and skipped translation.

The reply gave the correct total of 2,248,787 million dollars and cited page 5. It also correctly identified 2,240,734 residential and 8,053 commercial, which sum to the total. It led with the two components, so the reader still has to look for the requested total. The denial and competing weekly average disappeared. The result shows that Qwen can read the relevant row from this page. This single comparison cannot separate shorter input, page order and the removal of competing rows.

**Next experiment.** Test whether selecting a table by its heading, date and unit can reproduce this improvement automatically. Retain the heading, column labels, footnotes and physical page with each selected row. Compare on fresh development questions that require one table, questions needing multiple pages such as FR3, and cases where the requested value is missing. Check for lost evidence, wrong columns, unsupported absence claims, latency and output truncation before any held-out evaluation. A blanket one-page rule would discard one of the two required inputs for FR3.

## Method and limitations

The [development plan](cross-language-plan.md) was committed before running the controls. The control is automatic structured text at `ec0201c`, using the Indonesian wording from [the earlier experiment](rewordings.tsv). It already recognizes numbered references and table continuations. Both variants have the same page budget, escape template markers, check reading order on qualifying pages and keep the same final instruction. Neither run has tools or conversation history. The candidate uses a second, bounded inference only when the search signal is weak.

1. Start from the verified development PDF bytes and the Indonesian question. Skip a rewrite for explicit structural references, insufficient English text, or a distinctive matching word. In this experiment a distinctive word has at least four letters and appears on fewer than half the document's physical pages. The language checks are small heuristics.
2. The same local checkpoint translates only the question. The translation call has no document, previous answer, reference answer, target pages or tools. It uses at most 96 output tokens. No extra model, embedding service or vector index is involved.
3. Check for an incomplete reply, detectable changes to numeric literals, scales, uppercase identifiers and negation, or unexpected markup. Accept a query only when it adds a distinctive word and its best four-line passage scores higher. Retain the original query on a failed check. A higher score can also result from a longer question. The checks do not certify equivalent meaning, units or direction of a comparison.
4. Use the accepted text only to rank pages. The answering request carries the original question and selected PDF text. The translation is never inserted into the answer messages or a file path. Page references in a query can still affect retrieval. Cancellation and stream-cleanup errors terminate the inference path.

The [pair audit](pair_audit.py) compares model settings across runs, checks the original question in each final prompt, and looks for frozen source lines in the captured messages. It obtains the source lines only after inference. A matching line establishes availability only. The [selection probe](indonesian_probe.py) runs the query stage and counts both answer prompts without decoding answers. It performs its own fresh rewrites. Its times must not be added to the end-to-end pairs.

All runs use a local Linux CPU with four threads, llama.cpp b13041, Qwen3.5-4B Q4_K_M, reasoning disabled, seed 271828, temperature zero, 32,768 context tokens and no visual projector. Each live pair starts fresh. Wall time excludes server startup, includes extraction, selection, any rewrite and the final response, and is measured once per variant. Some local tests shared the CPU during control runs. Full responses are reviewed with knowledge of the variant. These are development diagnostics on English public documents. They do not qualify Apple Silicon, measure private documents, or establish general performance. The production agent, authorization checks and held-out split are unchanged.

## Reproduce

Follow the [setup](README.md) from the repository root. Use a fresh run prefix on repeats. The first command retrieves only the public development files. The probe runs actual local inference. PDFs and full transcripts stay outside Git.

```sh
dir=benchmarks/document_understanding
python3 -B "$dir/audit.py" fetch
python3 -B "$dir/check_cross_language.py"
python3 -B "$dir/check_selection.py"
python3 -B "$dir/smoke.py"
python3 -B -m unittest discover -s tests -p test_documents.py
run_indonesian_pair() {
    doc=$1
    case_id=$2
    for variant in control reform
    do
        extra=""
        if [ "$variant" = reform ]
        then
            extra=--reformulate
        fi
        python3 -B "$dir/run.py" --runtime llama.cpp --threads 4 --arms B \
            --adaptive-text --indonesian --document "$doc" --case "$case_id" $extra \
            --out "$dir/runs/repeat3-$case_id-$variant"
    done
}
run_indonesian_pair ecma404 JS1
run_indonesian_pair treaty-116-1 NA3
run_indonesian_pair fed2024 FR3
run_indonesian_pair fed2024 FR4
python3 -B "$dir/pair_audit.py" --prefix repeat3 > /tmp/raven-id-pairs.json
python3 -B "$dir/indonesian_probe.py" > /tmp/raven-id-coverage.json

# Post-hoc diagnostics, excluded from the primary score.
run_indonesian_direct() {
    python3 -B "$dir/run.py" --runtime llama.cpp --threads 4 --arms B \
        --adaptive-text --indonesian --reformulate --indonesian-answer \
        --document "$1" --case "$2" --out "$dir/runs/repeat3-$2-direct"
}
run_indonesian_direct treaty-116-1 NA3
run_indonesian_direct fed2024 FR4
python3 -B "$dir/pair_audit.py" --prefix repeat3 --answer-check > /tmp/raven-id-direct.json
python3 -B "$dir/run.py" --runtime llama.cpp --threads 4 --arms B \
    --document fed2024 --case FR4 --indonesian --pages 5 \
    --out "$dir/runs/repeat3-FR4-manual"
```

The recorded experiment ran all controls first, then all candidates. The reproduction loop alternates variants by question for convenience. Compare claims, references, usage and differences between runs. Generated wording and speed can vary.

To verify that the manual diagnostic kept the original page and instruction verbatim, run this from the same repository root. If a repeated automatic selection changes, inspect the new pages before comparing answers.

```sh
python3 -B - <<'PYTHON'
import json
from pathlib import Path
runs = Path("benchmarks/document_understanding/runs")
def content(variant):
    row = json.loads((runs / f"repeat3-FR4-{variant}/rows.jsonl").read_text())
    return row["request_steps"][0]["request"]["messages"][1]["content"]
auto = content("reform")
manual = content("manual")
first = auto.index("\n[Physical PDF page 1]")
fifth = auto.index("\n[Physical PDF page 5]")
assert manual == auto[:first] + auto[fifth:]
PYTHON
```
