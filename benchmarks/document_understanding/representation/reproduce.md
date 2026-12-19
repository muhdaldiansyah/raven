# Reproducing the whitespace comparison

Use a checkout of this research branch. The frozen documents and questions are from `f2118e6`. The inference runner and scoring rules were committed at `ad0bfeb`. The later scoring and tokenizer tools do not change the messages. The A and B labels in this study refer to layouts only. Neither arm runs the production agent.

## Check the recorded results offline

Python 3.12 and the existing Raven modules suffice for the scoring replay. No PDF fetch, installer, server or model is needed for these commands.

```sh
dir=benchmarks/document_understanding/representation
python3 -B "$dir/check.py"
python3 -B "$dir/score.py" > /tmp/raven-representation-scores.json
cmp /tmp/raven-representation-scores.json "$dir/results.json"
```

[Configuration](config.json) records the actual checkpoint and binary hashes and the run commit. Each line of [responses](rows.jsonl) is one generation in order with a random review ticket, exact returned text, finish reason, counts, Linux generation time including prefill, templated prompt digest and zero-based positions of two preselected landmarks. Request construction is deterministic except for the process-local server alias. To inspect the two exact message lists for a specified case and wording without launching a server, run this example.

```sh
python3 -B - <<'PYTHON'
import json, sys
sys.path.insert(0, 'benchmarks/document_understanding/representation')
import study
for arm in 'AB':
    print(json.dumps(study.messages('prior', 2, arm), ensure_ascii=False, indent=2))
PYTHON
```

## Repeat local inference

Use the [existing Raven setup](../README.md) with the matching installed Qwen3.5-4B Q4_K_M and llama.cpp b13041. The Linux run was built from llama.cpp revision `56354d960`. There is no projector. Run from a clean checkout and use a fresh run directory. The runner checks the four PDF digests even though transcription is already complete. The fetch below uses the existing development-only default. See the [source ledger](sources.md) to repeat the visual checks.

```sh
du_dir=benchmarks/document_understanding
dir="$du_dir/representation"
python3 -B "$du_dir/audit.py" fetch
python3 -B "$dir/study.py"
python3 -B "$dir/study.py" --run ir-repeat
```

The managed loopback server uses one slot and a new message list for every generation. Both server and requests disable prompt caching. Each request contains exactly a system and a user turn. All 36 prompts are checked before any answer. Input counting, applying the template and tokenizing generate no responses. The server exits when the run completes. Timing excludes launch and the separate preflight. Generation order is fixed, review order and ticket IDs are freshly randomized.

## Review before unmasking

Read only the new `runs/ir-repeat/masked.json`, the [questions](questions.json), [evidence](evidence.json) and [frozen rubric](protocol.md) during grading. A ticket's case and 1-based wording select the question. Do not inspect the new rows, timings, or previous grades. A genuine independent repeat needs a reviewer who has not seen the outcomes.

Record the TSV header `ticket`, `case`, `wording`, `flags`, `note` with tabs. Concatenate the rubric letters for true flags only, or use a hyphen for none. Write one row for every ticket, with a reason. Save and freeze the review before joining. For a new run, keep the review in the local run directory. For the original run the [review](review.tsv) was committed separately. The scorer checks for missing and duplicate tickets. It does not use exact text matching to assign semantic scores.

```sh
trial=benchmarks/document_understanding/runs/ir-repeat
dir=benchmarks/document_understanding/representation
python3 -B "$dir/score.py" --folder "$trial" --grades "$trial/review.tsv" > "$trial/results.json"
python3 -B "$dir/positions.py" --folder "$trial" > "$trial/positions.json"
```

The [position diagnostic](positions.py) launches the same local model solely for template and tokenizer endpoints. It regenerates every input and checks its SHA-256 against the actual transcript before comparing positions. A field is a maximal non-whitespace span in the evidence including delimiters and page markers. Measure the index of the token containing its first byte. For pairs of identical token length, count token IDs that differ across the full prompt. A zero field shift does not imply identical tokenization or identical embeddings. No inference or grading uses these diagnostics.

For the recorded inputs, run `python3 -B benchmarks/document_understanding/representation/positions.py` with the exact runtime and compare with [the recorded positions](positions.json). Timing variation and different anonymization IDs are expected. Shared source documents and common public text limit independence.
