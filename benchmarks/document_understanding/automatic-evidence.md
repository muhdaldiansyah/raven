# Automatic PDF evidence selection · development experiment 2

**CONTINUE_RESEARCH.** The automatic text candidate passed the [local development gates](development-plan.md) frozen in `e139fd8`. The most consequential change was recovering a prohibition and a cross-page error definition that the earlier structured-text path missed. The production Raven agent and held-out data are unchanged.

## Three live comparisons

The control is the original B workflow using up to three pages ranked by query words. Both workflows select evidence automatically. All three pairs use the same Qwen3.5-4B Q4_K_M checkpoint, Linux CPU, llama.cpp b13041, four threads, 32,768 context, temperature 0, reasoning off, seed 271828, 512 output tokens, no prior conversation and the same instructions. Both RFC pairs use no projector. Both ECMA runs load Q8_0 without sending an image. The original JS1 control comes from the earlier B run following A in the same server. All other cases started a fresh server. Wall times exclude startup and include document processing. Some CPU work overlapped with the tests.

| Question | Control pages → candidate pages | Control → candidate | Review of live answers |
| --- | --- | --- | --- |
| H32 · first frame on a control stream | 18, 21, 52 → 24, 35 | 131.27 → 75.77 s | The control reported missing evidence and then suggested an unsupported code. The candidate correctly cited the rule on 24 and H3_MISSING_SETTINGS (0x010A) on 35. |
| H34 · later GOAWAY identifiers | 15, 21, 32 → 21 | 112.77 → 54.45 s | The control reversed the restriction and misquoted the source. The candidate retained MAY and MUST NOT and cited page 21 correctly. |
| JS1 · object names and pair ordering | 5, 7, 11 → 11 | 108.00 → 38.50 s | Both answered both points correctly with physical page 11. The candidate stayed within the requested scope. |

[Reviewed responses, runtime hashes, input counts and sampled memory](paired-answers.json) include all six answers. All candidate conclusions were supported on manual inspection. The control had one fully correct answer and the candidate had three. Input tokens fell from 6,244 to 2,801 and elapsed time fell from 352.04 to 168.72 seconds across the three turns (52.1%). Output also fell from 521 to 323 tokens. These were selected diagnostic cases, with one timing observation each and unblinded review. The gain cannot be attributed solely to input length or projected across the whole corpus.

## How selection works

- Score four-line passages using word forms, adjacent query terms and uncommon capitalized identifiers. Preserve original text in the prompt. Allow one page when a passage clearly dominates. For ambiguous cases retain multiple candidates and use the existing page score to break ties.
- Follow numbered references and their continuation pages. For a code question, look for a symbol in the strongest passage and follow its exact name to a hexadecimal definition in the same PDF. There is no answer key, target page, case ID or filename input to the selector.
- For isolated uppercase modal verbs or negations, rerun layout extraction on the selected physical page using the same PDF bytes. Withhold the page if isolated markers remain or the tallies of normative tokens or symbols disagree. This is a consistency check. Swapped clauses can preserve every token. Poppler is only exercised on verified public benchmark PDFs.
- Cache extraction and candidate layout text within a single document instance. Keep the pypdf pages unchanged for future ranking. Replacements go through existing prompt escaping, page limits, token preflight and the untrusted-document instructions. The benchmark B workflow reads a checked corpus snapshot and has no tools. Production authorization and compaction remain outside this experiment.

## Coverage and sensitivity

Each cell below shows questions with **all reference pages selected**, followed by combined B prompt tokens on fresh requests. The scan is excluded. A page can lack readable evidence, especially a diagram. A correct answer can also use an alternate page. Only the three original questions above were answered by Qwen in this pilot.

| 20 questions each | Original B | Frozen candidate | After structural fixes |
| --- | ---: | ---: | ---: |
| Original development | 15 · 44,970 | 20 · 36,380 | 20 · 36,380 |
| English rewrites | 13 · 43,921 | 17 · 38,720 | 20 · 40,748 |
| Indonesian rewrites | 13 · 41,047 | 15 · 39,626 | 16 · 38,518 |

The five original gains were AT1, AT4, H32, H33 and FR4. The 19.1% token reduction cleared the 10% target with no original hit lost. An early prototype had missed JS3 and FR3. Close-score handling and generic acronym weighting were adjusted on development data before the live pilot.

The [rewrites](rewordings.tsv) were written after freezing the first candidate. The [first results](selection-results.json) exposed a regression on FR3 in English. The control retained a financial table spanning pages 6 and 7. The candidate lost the continuation on page 7. The follow-up recognizes a repeated title marked “continued”, preserves already complete pairs, parses coordinated section references, recognizes Indonesian reference labels and deprioritizes a contents page. The first attempt at following continuations displaced two original hits, which led to the complete-pair guard.

The [follow-up results](structure-results.json) reflect adjustments informed by the rewrites. Treat them as development data. All 20 original selection records stayed identical. Regenerating the prompts for H32, H34 and JS1 reproduced the system and user messages captured in the three live candidate runs. The live answers were not counted again. English rewrite coverage improved at the cost of 2,028 more prompt tokens over the frozen candidate.

Remaining Indonesian misses are NA3 (two letters), JS1 (JSON object semantics), FR3 (asset and liability totals) and FR4 (mortgage-backed securities supplement). English source vocabulary and Indonesian question terms often have few matches. A useful next comparison is a query reformulation using the same Qwen model only when evidence is weak. Account for that extra inference and check that it preserves numbers and negations. None of these 60 formulations are independent held-out evidence.

## Sequential read experiment

The [offline window prototype](page_windows.py) adds physical-page markers and reports the next line and character offset, with a maximum of 200 lines and 12,288 bytes per tool body. It advances by complete lines where possible and splits an oversized line at a Unicode character boundary. Offsets refer to sanitized text within the same in-memory snapshot. The verifier checks the rendered labels, content, cursor continuity and Raven's actual output bound.

[Six-document replay](page-windows.json) reconstructed all 4,451 numbered lines in 26 windows, including empty-page placeholders. The largest body was 12,241 bytes. A separate synthetic text stress case with multibyte characters and template delimiters required five windows and reconstructed the sanitized text. The prior fixed-stride simulation lost part or all of 164 lines. This prototype models tool bodies only. Integrating it would require preserving authorization and file identity on every continuation.

## Reproduction

Start at the checkout root with the [pinned setup](README.md) and Poppler. Commands below reproduce the current structure-aware selector and fresh control runs. To reproduce the pre-fix rewrite scores, run the selection probe at revision `ef60eac`.

```sh
dir=benchmarks/document_understanding
python3 -B "$dir/audit.py" fetch
python3 -B "$dir/check_selection.py"
python3 -B "$dir/smoke.py"
python3 -B "$dir/page_windows.py" > /tmp/raven-windows.json
diff -u "$dir/page-windows.json" /tmp/raven-windows.json
python3 -B "$dir/selection_probe.py" > /tmp/raven-selection.json
diff -u "$dir/structure-results.json" /tmp/raven-selection.json
python3 -B -m unittest discover -s tests -p test_documents.py

run_raven_text_pair() {
    doc=$1
    question=$2
    shift 2
    for mode in control automatic
    do
        option=""
        if [ "$mode" = automatic ]
        then
            option=--adaptive-text
        fi
        python3 -B "$dir/run.py" --runtime llama.cpp --threads 4 --arms B \
            --document "$doc" --case "$question" $option "$@" \
            --out "$dir/runs/repeat2-$question-$mode"
    done
}
run_raven_text_pair http3 H32
run_raven_text_pair http3 H34
run_raven_text_pair ecma404 JS1 --projector .raven/document-understanding/mmproj-Qwen3.5-4B-Q8_0.gguf
```

The runner rejects manual page selection, layout overrides, held-out questions and other arms when automatic text selection is enabled. The experiment still needs blind scoring on fresh material, checks of unavailable-answer behavior, and target Mac measurements before any production decision.
