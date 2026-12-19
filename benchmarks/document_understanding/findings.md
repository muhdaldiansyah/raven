# Where Raven loses PDF evidence

**Decision · CONTINUE_RESEARCH**

Raven can report a longer line range than the model actually receives. Fixing that mismatch would prevent a reader from skipping evidence. A separate physical-page field would make citations verifiable. Both changes can be tested with existing authorization, snapshot limits and the same Qwen model. No production code has changed.

**Production follow-up.** The measurements below describe the pre-cursor reader. Use revision `68e1ccc` to replay that implementation. On current code, `diagnose.py --verify-reads` retains the historical line simulation and adds `production_cursor` under each development document. The new check follows authorized continuations to EOF and reconstructs the sanitized lines and physical page boundaries. It verified 4,451 lines across 26 reads, including scan placeholders. This measures delivery of extracted text. It cannot verify the extraction against the rendered PDF or establish answer accuracy.

The local Qwen3.5-4B Q4_K_M agent followed a cursor to line 201 and returned the correct receipt code at the end of a five-page test PDF. For a second request restricted to RFC 9114 lines 975–1005, it correctly said the identifier cannot increase, yet ignored the reading-order warning. Both requests explicitly asked for the physical page. Both answers omitted it. The operation record therefore displays the page range and any warning independently. These two probes do not establish improved reasoning or reliable citations.

A repeated first read of RFC 9114 took 2.85 ms with the extraction cached, compared with 1,493 ms after a session reset. To reproduce the comparison, warm up once, then repeat three pairs of `agent.reset()` followed by two identical authorized default `read_file` calls for `http3.pdf`. Measure each dispatch with `perf_counter` and compare medians. The measurements cover local Linux tool execution with pypdf 7.4 and an automatic approval policy. They exclude model inference and human approval time.

## PDF Reading Integrity verification on M2

The review ran on Apple M2 with macOS 27.2.1, Python 3.15.2, pypdf 7.4.0 and Poppler 26.01.0. Four new regressions failed on `9ba9bde` and passed with the fixes. They cover an explicit range clipped at 12 KiB, a multi-fragment UTF-8 line at the range boundary, retention of the full reading-order warning for physical pages 2 and 4 after tool-message compaction, and audit hash stability across fresh snapshots. The focused run passed 110 tests. It checked fresh approval and bounded file reads on every long-line fragment, rejection after a changed file, and rejection of an edited cursor end line. The full suite ran 823 tests with 805 passed and 18 skipped.

Two separate `audit.py inspect` processes produced identical JSON reports for the six pinned development PDFs, including four first reads with continuations. The hash retains the cursor's position and range while excluding its snapshot-specific check. `diagnose.py --verify-reads` reconstructed 4,451 lines and physical page boundaries over 26 authorized reads. The largest tool response was 12,212 bytes. This run checked tool behavior and extraction delivery without model inference or held-out PDFs.

```sh
python3 -B -m unittest discover -s tests -k test_pdf_read -k test_documents \
  -k test_read_validation -k test_intra_turn_compaction -k test_verified_feedback \
  -k test_actionable_feedback -k test_result_chaining
python3 -B benchmarks/document_understanding/audit.py inspect
python3 -B benchmarks/document_understanding/diagnose.py --verify-reads
```

## What was measured

The development split has six real PDFs with four questions each. This report uses deterministic extraction and page-selection checks across all 24, plus targeted Qwen runs on JS1, JK2, AT2 and H34. Manual page choices isolate what the model can do once it has the relevant page. They cannot establish automatic retrieval quality. The 16 held-out questions received no inference. These are exploratory diagnostics before acceptance thresholds, with no production selector or prompt change.

The recorded model is Qwen3.5-4B Q4_K_M on llama.cpp b13041, CPU Linux x86_64, 4 threads, 32,768 tokens, reasoning off, temperature 0, seed 271828, 512 output tokens per generation. The first three cases use the same Q8_0 projector for both text and image paths, except for a separate JS1 memory check. The H34 pair uses the same checkpoint without the projector. Timings include evidence preparation and generation after server startup. These are single observations. Some extraction checks and tests shared the CPU during timing, particularly during JS1 A. Keep performance separate from Apple Silicon measurements.

## 1. Can the evidence reach the model?

The [development replay](development-diagnostics.json) checked specific source passages against the first default read. Only 8 of 19 text anchors were completely visible. Eleven needed another read to include all specified lines. Four scan questions and the question about an exact diagram label had no corresponding text anchor. Other passages could also support an answer.

The agent requests up to 200 lines by default. The workspace builds its header before the tool registry applies a 12,288-byte limit to the numbered output. The truncation marker tells the model content was clipped, yet the header can still say 1–200. The first read delivers complete lines through 165 in the paper and 174 in the Fed release. Starting at 201 would miss the head count on line 174 of the paper and the 2,248,787 figure on line 183 of the release.

| File | Flattened lines | Missing or partial lines when advancing by 200 | Missing or partial when resuming after last complete line | Calls per strategy |
| --- | ---: | ---: | ---: | ---: |
| Accession protocol | 150 | 0 | 0 | 1 |
| Transformer paper | 845 | 61 | 0 | 5 |
| ECMA-404 | 332 | 0 | 0 | 2 |
| RFC 9114 | 2,707 | 25 | 0 | 14 |
| Fed H.4.1 | 414 | 78 | 0 | 3 |
| NARA scan | 3 placeholders/separators | 0 | 0 | 1 |
| Total | 4,451 | 164 | 0 | 26 |

The two simulated callers each consumed 26 windows. Every distinct window was checked byte for byte through the authorized Raven tool, reusing identical offsets for verification. The replay compares two continuation policies. Raven can choose any range, including overlap. It does not always advance by 200. Coverage of a scan placeholder still leaves the image unread.

**Candidate test.** Return the last fully delivered line, the next cursor and a physical-page span calculated on the same verified snapshot. Budget header and footer before clipping. A single oversized line needs a UTF-8-safe partial-line cursor to guarantee forward progress. Check multibyte text, an exact boundary, a file changing between reads, revoked permission, an injected instruction and an oversized line. Preserve the untrusted tool boundary. Invalidate cached evidence when the workspace, authorization scope, file identity, content or extraction settings change.

## 2. ECMA-404 · correct rule, wrong physical page

JS1 asks whether JSON object names must be unique and whether name/value order has assigned significance. Both answers are no. Section 6 is printed as page 3, which is physical PDF page 11. That distinction is visible in the document. The pypdf output includes the printed footer at line 222 with the evidence at lines 227–230.

| JS1 run | Prompt tokens across calls | First visible text | Total | Review |
| --- | ---: | ---: | ---: | --- |
| A · authorized agent | 12,829 | 555.18 s | 598.63 s | Both correct, cited page 3 and relevant lines. Failed the physical-page request. |
| B · automatic pages 5, 7, 11 | 1,727 | 64.59 s | 108.00 s | Correct with page 11 and quotes. Added an unrequested point about arrays, supported by section 7. |
| B · manual page 11 | 527 | 18.78 s | 36.53 s | Correct and focused with the right physical page and quote. |

The baseline made two different authorized reads. The first generation requested the default range, the second requested lines 200–332, and only the third generation had the relevant passage. Input counts were 1,574, 4,578 and 6,677, with 65.36, 200.27 and 332.53 seconds per step. The inference calls account for about 598.16 of 598.63 seconds. The 12,829 sum includes repeated prefixes. The maximum single input was 6,677. This case shows a cost of repeated inference with progressively larger prompts. Caching extraction by itself would leave this cost largely intact.

In this example, A took about 5.5 times as long as B. Page selection, tool availability, instructions, generation count and representation all changed together. The manual page happens to rank first here. One-page automatic selection misses evidence on other questions.

**Trace note.** In the JS1 run at `3dc509f`, earlier request logs shared the appended message list. The recorded byte counts uniquely identify prefixes of 2, 4 and 6 messages. Recounting those prefixes against the live server returned 1,574, 4,578 and 6,677 tokens, matching independent generation usage. Step timing, calls and replies were recorded live. The original local log is unchanged. Commit `06dae35` snapshots the list at dispatch and adds a regression assertion. The reviewed [answers and measurements](linux-diagnostics.json) omit the actual PDF bodies.

## 3. Where three pages are insufficient

Whole-document RFC 9114 input measured 39,035 tokens including the page labels and system instruction, even before the question. The available input budget is 32,000 after reserving 512 output tokens and the 256-token margin on this runtime. Page selection can miss critical evidence even when the selected input fits.

The [context probe](context-linux.json) measures fresh B requests without history. Coverage requires every specified physical page. On the full development split, the baseline page selector covers 19/24 and a diagnostic using numbered sections, figures and tables covers 21/24. Both trivially include both pages of the small scan in all four scan cases. The table excludes those cases. Coverage can include a page with missing text or miss an alternative valid citation. It measures a selection property only.

| Text selection | All indicated pages covered | Combined prompt tokens | Median | Maximum |
| --- | ---: | ---: | ---: | ---: |
| Top 1 by query words | 9/20 | 17,134 | 825.5 | 1,381 |
| Top 3 by query words | 15/20 | 44,970 | 2,128 | 3,771 |
| Top 5 by query words | 17/20 | 68,360 | 3,420 | 5,413 |
| Numbered references, up to 3 | 17/20 | 44,338 | 2,044.5 | 3,771 |
| Manual reference pages | 20/20 by construction | 19,473 | 803 | 2,007 |

The numbered-reference diagnostic covered as many cases as the top five while using 35.1% fewer combined input tokens. No quality or latency gain is inferred from these counts.

The methods miss different source passages. Top five recovers AT1 and FR4 at rank four. Following explicit reference labels plus one continuation page recovers AT4 (ranks 9 and 7) and H33 (rank 16). Taking the first heading match loses H31 by choosing the contents page. Preferring a matching heading already in the baseline selection keeps H31. This exploratory rule uses the development corpus and still needs independent testing.

| Remaining miss | Diagnosis | Smallest useful test |
| --- | --- | --- |
| AT1 | The requested definition on page 3 ranks fourth. The tokenization splits “sub-layers”, while the question says “sublayers”. Page 5 also contains the number 512. | Check whether the alternate passage supports the requested quantity. Compare phrase and hyphen normalization on all cases. |
| H32 | The rule on page 24 ranks eighth. The definition on page 35 ranks eleventh. The selected pages 18, 21, 52 do not contain the two-part proof. | Retrieve a paragraph containing both “control stream” and “SETTINGS”, then follow an error identifier taken from the paragraph to its definition. The expected link is H3_MISSING_SETTINGS → 0x010A. Require both sources, without preloading the expected identifier. |
| FR4 | Pages 2, 3 and 5 tie for word score. Earlier pages win the tie, dropping the requested supplement on page 5. Page 4 also reports the value. | Rank table titles and row labels separately from repeated financial vocabulary. Check units, date and scope before accepting another table. |

## 4. When a page image helps

For JK2, both NARA scan pages are text-empty. With text alone the model correctly reported that the available evidence was insufficient. This is still an unanswered, answerable question. Vision read “Box 8” at the lower left of page 1.

| JK2 input | Prompt tokens | First visible text | Total | Result |
| --- | ---: | ---: | ---: | --- |
| B · extracted text, pages 1–2 | 178 | 6.53 s | 18.26 s | No answer |
| C · images, pages 1–2 | 3,162 | 219.85 s | 232.85 s | Correct with location |
| C · manual cover image | 1,655 | 119.59 s | 131.44 s | Correct with location |

The cover JPEG hash matches across the two C runs. With both images, 94.4% of the elapsed time preceded the first visible text. Omitting the second page removed 47.7% of prompt tokens and 43.6% of elapsed time. The two runs used separate server launches, and the two-page run followed a text request. This is one cover-specific example. A “cover” cue is worth testing. A question spanning the cover and memo, such as JK4, still needs both.

AT2 asks for the next block on a specific arrow in Figure 1 of the Transformer paper. Physical page 3 was fixed manually in both arms. The captured text is identical after joining D's text parts. It describes residual connections and normalization, but the exact label “Add & Norm” is absent from all 15 extracted pages. The rendered figure clearly places that block above masked multi-head attention on the decoder side.

| AT2 input | Prompt tokens | First visible text | Total | Result |
| --- | ---: | ---: | ---: | --- |
| B · page 3 text | 564 | 22.72 s | 91.27 s | Incorrectly chose the feed-forward network. The quoted prose fails to establish the connection. |
| D · page 3 text and image | 2,062 | 124.63 s | 164.02 s | Correctly located “Add & Norm” above the masked attention block and cited Figure 1. |

B made a confident claim about a spatial relation with insufficient evidence. This combines representation loss, flawed inference, grounding and uncertainty. D recovered the relation at an additional 72.75 seconds on this CPU. This comparison holds selection and text fixed. One well-known diagram does not establish average visual reasoning performance or eliminate effects of prior training.

## 5. When the correct page still loses meaning

RFC 9114 page 21 permits several GOAWAY frames and prohibits increasing a subsequent identifier. Visual inspection confirmed both positions. Default pypdf returns “An endpoint  send multiple GOAWAY frames” and “in each frame  be greater than” with MAY and MUST NOT detached later. Another paragraph on the page describes a related restriction for clients, so the correct answer can still be inferred.

| Extractor | Lines consisting only of normative terms across 57 pages | Permission intact on page 21 | Prohibition intact on page 21 |
| --- | ---: | --- | --- |
| pypdf 7.4.0 plain | 242 | No | No |
| pypdf 7.4.0 layout | 0 | No | No |
| Poppler pdftotext 25.03.0 layout | 0 | Yes | Yes |

The detached-line count is a warning signal. The two broken phrases in pypdf layout show that zero detached lines does not establish correct word order. Measure preservation of whole conditions, units, table associations and negations against the rendered page.

The same Qwen checkpoint received the same question, system instruction and physical page in separate fresh processes. Both responses cited page 21. The following sentences are copied from the live replies.

| H34 representation | Input | Time | Model's rule for the identifier |
| --- | ---: | ---: | --- |
| B · pypdf plain | 860 tokens | 61.65 s | “The restriction is that the identifier in each subsequent frame must be greater than the identifier in any previous frame.” |
| B · Poppler layout | 811 tokens | 57.74 s | “The restriction is that the identifier in each subsequent frame MUST NOT be greater than the identifier in any previous frame.” |

The plain-text answer reversed the rule and quoted a second sentence about a larger identifier causing a connection error without resolving the contradiction. The layout answer matched the rendered page and quoted the negation. This is direct evidence of a material answer change when switching page representations. The extractors also differ in spacing, ligatures and other words, so the experiment cannot assign the entire effect to a single missing token. Test a reading-order check on susceptible pages and verify the clause as a whole before considering another production dependency.

## 6. Memory, validity and next decisions

A matched JS1 B text request on physical page 11 produced exactly the same 91-token answer with and without the Q8_0 projector. Both used 527 input tokens. The sampled peak resident memory of the server process was 5.71 GiB without the projector and 6.07 GiB with it, a difference of 363 MiB. Elapsed times were 39.44 and 36.53 seconds respectively. These separate single runs cannot establish a speed effect. The scan B/C process peaked at 6.33 GiB and the diagram B/D process at 6.27 GiB. Process-level peaks cover all arms in a launch. They do not measure system-wide memory pressure or the incremental cost of decoding one image.

Across 11 completed turns on four questions, the ten B/C/D preflight counts matched server input usage, including visual prompts. The baseline A used its existing tool loop and was checked per generation. The paired runs use the same question. B, C and D share a system instruction. A uses Raven's usual agent prompt. The actual answers were reviewed with knowledge of the arms. This is a diagnostic analysis, with no blind accuracy estimate.

The benchmark sends image requests through Raven's streaming transport. Production session compaction still assumes text. No streaming cancellation, recovery, post-compaction image turn, sustained memory pressure or swap qualification is claimed here. The Linux measurements do not predict M2 or Kapitsa behavior.

### What to test next

1. **Reliable reads and citations.** Follow the [page flattening](../../raven/agent/documents.py#L81), [workspace header](../../raven/agent/workspace.py#L417), [byte cap](../../raven/agent/registry.py#L179) and [untrusted result formatting](../../raven/agent/loop.py#L65). Compare an experimental cursor and separate physical and printed page identifiers against the same tool transcript. Check no skipped content and no fabricated physical page on a document with front matter.
2. **Keep the evidence small and complete.** Compare the current selector, numbered references and a second lookup by an identifier extracted from the first passage. Include single-page, cross-page, ambiguous headings and unavailable-answer cases. Preserve the paragraph, row headers and relevant units. Charge all lookups and all generations to the user turn. Distinguish a failure to retrieve a page from a failure to interpret a page already present.
3. **Use visuals where they can change the evidence.** Test support for explicit location cues and diagram labels, text-empty scans and conflicting reading order. If the claim depends on an image, supply the image or state what could not be verified. Distinguish failure to extract a fact from evidence the fact is absent. Keep original snapshot verification, image limits and untrusted content treatment.
4. **Qualify on the target.** Finish a development baseline on the M2, freeze quality and latency thresholds before method tuning, then compare fixed methods with the same runtime and quantization. Grade correctness, physical evidence, scope, unsupported claims and abstentions independently. Keep the four held-out PDFs sealed until final scoring. Require cancellation during prefill and streaming, recovery, context accounting across compaction, normal-chat regressions, paired peak memory and swap checks before a production decision.

## Reproduce from the repository root

Use the pinned Raven installation, Poppler and public development corpus described in the [README](README.md). The replay checks every distinct read window with the actual tool. The context probe launches one local text server, counts inputs and exits without generating answers.

```sh
dir=benchmarks/document_understanding
python3 -B "$dir/audit.py" fetch
python3 -B "$dir/diagnose.py" --verify-reads > /tmp/raven-evidence.json
diff -u "$dir/development-diagnostics.json" /tmp/raven-evidence.json
python3 -B "$dir/context_probe.py" > /tmp/raven-context.json
diff -u "$dir/context-linux.json" /tmp/raven-context.json
python3 -B "$dir/smoke.py"
python3 -B -m unittest discover -s tests -p test_documents.py
```

Use a fresh run directory for each invocation. With matching public assets, the following shell commands reproduce the inputs. Sampling, generated text and latency can vary. Each manual run is a diagnostic on a single development question. The Poppler variant still performs the default pypdf extraction and then replaces the chosen page with its layout text. Its elapsed time includes both operations.

```sh
dir=benchmarks/document_understanding
projector=.raven/document-understanding/mmproj-Qwen3.5-4B-Q8_0.gguf
run_raven_pdf_case() {
    label=$1
    shift
    python3 -B "$dir/run.py" --runtime llama.cpp --threads 4 --out "$dir/runs/repeat-$label" "$@"
}
run_raven_pdf_case js1-ab --document ecma404 --case JS1 --arms AB --projector "$projector"
run_raven_pdf_case js1-p11 --document ecma404 --case JS1 --arms B --pages 11 --projector "$projector"
run_raven_pdf_case js1-p11-no-projector --document ecma404 --case JS1 --arms B --pages 11
run_raven_pdf_case jk2-bc --document 104-10004-10143 --case JK2 --arms BC --projector "$projector"
run_raven_pdf_case jk2-p1 --document 104-10004-10143 --case JK2 --arms C --pages 1 --projector "$projector"
run_raven_pdf_case at2-p3 --document transformer --case AT2 --arms BD --pages 3 --projector "$projector"
run_raven_pdf_case h34-plain --document http3 --case H34 --arms B --pages 21
run_raven_pdf_case h34-layout --document http3 --case H34 --arms B --pages 21 --poppler-layout
```

Raw transcripts remain in the ignored `runs/` directories. The versioned summary contains reviewed outputs on public documents, hashes of local rows, and the runtime configuration. Review future logs before sharing. Keep private source material out of Git.
