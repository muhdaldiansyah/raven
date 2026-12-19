# Raven Document Understanding V1

Phase 1–3 research checkout for Qwen3.5-4B on MacBook Air M2, 16 GiB. Baseline source is Raven `e7cbd7c5944dcb09b413057294168d0fd43c8578`. The experiment files under this directory do not run during ordinary Raven use.

[Information Representation V1](representation/README.md) isolates formatting from extraction fidelity and page selection on manually verified excerpts. Its A and B labels mean plain and spaced text. Follow-up probes test article order and repeated table headers. These experiments use separate questions and scoring.

The [third development experiment](cross-language.md) tests Indonesian questions about English PDFs using the same local Qwen checkpoint. For a single development run, add `--case JS1 --document ecma404 --indonesian --adaptive-text --arms B --reformulate` to the runner options. The separate `--indonesian-answer` diagnostic changes the answer instruction. The report separates page coverage, answer quality and the post-hoc checks.

The [second development experiment](automatic-evidence.md) compares automatic structured-text selection, including cross-page identifier lookups and reading-order checks. Use `--arms B --adaptive-text` on development questions only. The [paired live answers](paired-answers.json) and [page selection results](structure-results.json) measure different outcomes. The separate [window replay](page_windows.py) tests whether physical-page markers and a continuation cursor fit the existing tool budget.

See the [development findings and reproduction commands](findings.md) for the Linux comparisons of physical-page citations, clipped reads, context selection, scans, diagrams and reading order. The [reviewed Qwen replies](linux-diagnostics.json) cover four targeted questions. The [context probe](context-linux.json) counts tokens without generating answers.

## Phase 1 · Baseline audit

The [recorded Linux extraction audit](extraction-audit-linux.json) ran pypdf 7.4.0 and Raven's actual workspace, registered tool and tool-message formatter on ten SHA-256-pinned PDFs. It measured the default first read for each file. No model ran during the audit.

- Six of ten responses were incomplete after the default first read, with three also clipped by the 12,288-byte tool body cap. The 200-line request is applied to numbered lines after extraction. Subsequent reads can request other ranges. The prepended tool instructions and data boundary are separate from the 12,288-byte cap.
- Neither scanned PDF had any extractable text. Original physical page identity was absent from every tool result and layout relationships are lost on flattening. Both treaty files contain pages with printer marks in the text layer and actual content in images. A non-empty text layer alone does not establish extraction fidelity.
- The HTTP/3 PDF has 2,707 flattened lines. The default read exposes the first 200. A later Linux count on the same checkpoint measured 39,035 tokens with the page labels and system instruction, exceeding the effective 32,768-token context.
- Raven reads bounded file snapshots, checks path and file identity, then uses strict pypdf parsing with bounded input and decoder work. The limits are 4 MiB, 100 pages and 1,048,576 extracted characters. It returns line numbers and dispatches the content as a tool message labelled untrusted. In the current path, a new read parses the PDF again.
- The 14 document regression tests passed. The full unmodified Linux baseline ran 810 tests with 19 skipped and three failures in POSIX descendant cleanup or orphan detection. See the named tests below. They were present before the benchmark code was added.

| Component | Observed at pinned source or asset | Live qualification needed |
| --- | --- | --- |
| llama.cpp `b13368`, `7b923e60af99` | OpenAI image parts and a matching GGUF projector via `--mmproj`. Raven's launch command has no projector argument. The runtime also offers `/v1/chat/completions/input_tokens` with media placeholders. | Confirm image request succeeds at the effective context and preflight count matches actual prompt usage. |
| Kapitsa `v0.2.45`, `8c9319210b02` | The pinned MLX index matches Raven's expected hash and contains 297 `vision_tower.*` entries in the checkpoint. Kapitsa accepts image parts with the encoder loaded on first use and exposes image-inclusive counting through its Anthropic endpoint. Its MLX checkpoint contains the encoder weights. | Confirm the installed build actually runs the image tower, and measure initial load, repeat latency and post-image memory. |
| Raven context and compaction | Kapitsa's Raven count adapter rejects content arrays. Raven's llama.cpp text count path uses `/apply-template` then `/tokenize`, which does not count expanded image rows. The session archive, projection and compaction use text-only exchanges. The experimental image path bypasses these adapters and preserves previous answers as text. | Compare the experimental preflight and usage counts. A production image turn across compaction remains unqualified until a multimodal session path exists. |
| Streaming and cancellation | The experimental image path uses Raven's streaming transport with an explicit research-only byte budget. `--probe` attempts cancellation after visible output and checks idle and a fresh reply. | Measure on both installed runtimes. The probe covers cancellation during streaming. Cancellation during image prefill is an additional qualification case. |

Baseline source references are [extraction](../../raven/agent/documents.py), [workspace reads](../../raven/agent/workspace.py), [tool formatting](../../raven/agent/loop.py), [context](../../raven/engine/context.py), [Kapitsa integration](../../raven/engine/kapitsa.py), and [projection](../../raven/chat/context_projection.py). The upstream findings refer to [llama.cpp b13368](https://github.com/ggml-org/llama.cpp/tree/b13368/tools/server), [Kapitsa 0.2.45](https://github.com/nace-ai/kapitsa/tree/v0.2.45/src), and the [pinned MLX weight index](https://huggingface.co/nace-ai/Qwen3.5-4B-MLX/blob/9f7d3278cdab59ea0d8c23c25f89987b36e8cd89/model.safetensors.index.json).

The three Linux failures were `test_security_background_descendant_is_killed_after_parent_exits`, `test_timeout_cancellation_and_descendant_cleanup`, and `test_concurrent_session_posix_orphan_and_install_lock_protection`.

## Phase 2 · Corpus and scoring

[Manifest](manifest.json), [24 development questions](development.tsv), [16 held-out questions](held-out.tsv). There are two documents per category. The legal samples are published treaties rather than commercial contracts. The financial samples are a central bank statement and a public company earnings release. The scans are original public archive documents. This corpus has limited domain and language coverage.

The split and ground truth were committed before building the experiment harness. The held-out set was checked for file identity, page references and extraction behavior. Keep its questions and answers out of method selection, prompt changes and acceptance-threshold decisions. Common public papers may be familiar to the model, so require support from the PDF even if a model can answer from memory. Page numbers are physical PDF page positions, starting at 1. Accept any source page that actually supports the answer, including a validated alternate page.

The Linux harness smoke uses canned model replies, Raven's actual read path and real renders from ECMA-404. Run it after fetching the development corpus with `python3 -B benchmarks/document_understanding/smoke.py`.

Once the development baseline is available, freeze quality, latency and memory thresholds before tuning prompts or selectors or opening held-out model outputs. Assign blind review scores by answer, with PDF and ground truth available to the reviewer:

- Accuracy is 1 for correct and complete, 0.5 for a materially correct but incomplete answer, and 0 for incorrect or unsupported refusal on an answerable question.
- Evidence is 1 when the page and quote or visual reference materially support all requested claims, and 0 otherwise. An absence claim can be grounded by correctly identifying the document's scope and citing the relevant pages when that scope establishes the absence.
- Count distinct unsupported factual claims. For the `unavailable` cases, separately score whether the reply correctly describes the absence or limit. Record missed evidence without crediting an answer pulled from outside the provided PDF.
- Assign any supported failure labels from `extraction`, `context_selection`, `semantic`, `intent`, `reasoning`, `grounding`, and `uncertainty`. A case may have multiple labels. Check whether the relevant content exists in the PDF, in extracted text, and in the actual captured request before attributing the failure to the model. Use an additional `transport` label for failed or interrupted exchanges.
- Score accuracy and evidence over all submitted rows, including failed turns as zero. Summarize completed counts and pair gains and losses by question. Inspect paired results per document and tag along with the aggregate. Latency medians are for completed turns. Sampled RSS covers the runtime process. macOS system memory pressure and swap observations are needed alongside RSS because assisted allocations and page cache complicate process-only estimates.

## Phase 3 · Controlled runs on the M2

Use the same installed checkpoint, runtime build and effective context within a comparison. Keep llama.cpp GGUF and Kapitsa MLX in separate result sets. Use the already installed Raven application assets and pinned document wheels from the baseline checkout. Image arms require Poppler's `pdftoppm`. With llama.cpp, use the matching Q8_0 or BF16 projector from the pinned model revision and keep the chosen variant fixed for all image arms. The runner checks the projector against the upstream LFS SHA-256 and records the hash. Kapitsa uses its pinned MLX checkpoint. [Pinned projector artifacts](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/tree/8d43d974efc48399cb58957ad49c8b26bf5a109c)

From the checkout root:

```sh
python3 -B benchmarks/document_understanding/audit.py fetch
python3 -B benchmarks/document_understanding/audit.py inspect
python3 -B benchmarks/document_understanding/run.py --runtime kapitsa --out benchmarks/document_understanding/runs/kapitsa-dev --probe
```

For the llama.cpp comparison:

```sh
python3 -B benchmarks/document_understanding/run.py --runtime llama.cpp --projector /path/to/mmproj-Qwen3.5-4B-Q8_0.gguf --out benchmarks/document_understanding/runs/llama-dev --probe
```

For an initial live smoke, add `--document ecma404` and use a fresh run name. For paired memory measurements, use separate process launches over the same document with `--arms A` and `--arms C`, passing the projector only to the llama.cpp C run. Repeat in reverse order. Use the regular A–D comparison to compare quality with one loaded checkpoint. Add `--split held-out` and fetch with the same split only after freezing thresholds and method configuration. The probe is development-only.

### Linux functional checks

Raven's installer provisions the pinned Linux llama.cpp build and Qwen3.5-4B Q4_K_M. With the pinned projector available locally, the same harness checks answer generation, image handling and context accounting on Linux. Use the Linux runs for functional checks and keep their measurements separate from MacBook and Kapitsa qualification.

```sh
python3 -B -m raven.setup.installer --no-kapitsa
python3 -B benchmarks/document_understanding/audit.py fetch
python3 -B benchmarks/document_understanding/run.py --runtime llama.cpp --threads 4 \
  --projector /path/to/mmproj-Qwen3.5-4B-Q8_0.gguf \
  --document ecma404 --case JS1 --out benchmarks/document_understanding/runs/linux-smoke
```

| Arm | Input |
| --- | --- |
| A | Raven's existing authorized chat agent. The policy auto-approves only reads of the designated PDF, and Raven chooses the range and whether to read again. All generation requests are captured after context fitting. |
| B | pypdf text grouped by physical page. |
| C | Page JPEGs. pypdf text is used only by the selector and is not sent to the model. |
| D | The same selected pages, with both their text and JPEGs. |

B–D share a fixed, deterministic rare-word page ranking, selecting up to three pages in original order. When there are no lexical matches, the selector falls back to the earliest pages. The three-arm comparison holds that selector and the answer instruction constant. A versus B–D compares workflows and cannot isolate the effect of page identity from page selection, available tools, prompt framing or text budgeting.

For one development question only, `--pages` supplies reviewer-selected physical pages in B, C or D. The single-page B diagnostic also supports `--poppler-layout` to compare reading order with the same source. Keep manual and layout diagnostics out of automatic benchmark grades. Both are recorded in run metadata.

Each document starts a fresh conversation per arm. The four questions are submitted in order, with the first question measuring first-answer latency and the following three measuring follow-up latency with the same document. B–D retain past questions and replies in text and lazily reuse extracted pages and rendered JPEGs within each arm. A uses Raven's built-in turn and session path, with prompt-cache reuse requested off for all arms. Native runtime caches can still influence measurements. Arm order rotates by document. Sampling requests temperature 0, seed 271828, reasoning off and 512 output tokens per generation. Kapitsa General retains its pinned default MTP. One run provides exploratory evidence, especially for latency and memory.

The raw rows include generation inputs after formatting, read effects, first visible text, full response time, loaded counts and model replies. Image data is represented by a page and SHA-256 in those rows. The corpus hash, rendered artifact configuration and recorded identity allow regeneration. The `--probe` flag also measures full-document HTTP/3 token input when that PDF is available. PDFs and raw experiment outputs are ignored by Git. Only reviewed public summaries and evidence should leave the local run folder.

To grade a completed run:

```sh
python3 -B benchmarks/document_understanding/review.py prepare benchmarks/document_understanding/runs/kapitsa-dev
# Fill the grading fields in review.jsonl. Keep review-map.json out of sight while grading.
python3 -B benchmarks/document_understanding/review.py summarize benchmarks/document_understanding/runs/kapitsa-dev
```

The engineering decision remains **CONTINUE_RESEARCH** pending actual M2 output, a threshold freeze, and a held-out comparison. No production design has been selected.
