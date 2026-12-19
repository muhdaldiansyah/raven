# Reproduce the nine additional responses

[The plan](plan.md) and [transformations](../diagnostic.py) were frozen at `c4fc9e6`. The [original primary run](../rows.jsonl) supplies nine A answers. No follow-up is pooled with primary grades. The follow-up uses the same checked, local setup and four development files as the [main procedure](../reproduce.md).

From a clean checkout run the following to score the archived responses offline.

```sh
dir=benchmarks/document_understanding/representation
python3 -B "$dir/score_followup.py" > /tmp/raven-representation-followup.json
cmp /tmp/raven-representation-followup.json "$dir/followup/results.json"
```

To generate nine new answers use a fresh directory. The exact server executable from the primary run is required for this replay. Launch and input checks also verify the context, checkpoint pin, settings, PDFs and original prompt hashes. Each response has a random ID. The [key](key.json) links blinded tickets to response IDs in the two archives, so leave it unopened until review is complete.

```sh
dir=benchmarks/document_understanding/representation
python3 -B "$dir/diagnostic.py" --run ir-repeat-followup
```

Review the 18 shuffled entries in `runs/ir-repeat-followup/masked.json` with the same question file and frozen rubric. Freeze the TSV under that run folder before matching. The scorer reports discrepancies on regraded controls, always retaining the first control scores.

```sh
trial=benchmarks/document_understanding/runs/ir-repeat-followup
dir=benchmarks/document_understanding/representation
python3 -B "$dir/score_followup.py" --folder "$trial" --grades "$trial/review.tsv" > "$trial/results.json"
```

The raw trace reports a signed token distance from the first occurrence of each original landmark. After reordering, the sign can flip. After repetition the first occurrence still means the original header. It does not measure the distance to the closest copy.

Run `python3 -B benchmarks/document_understanding/representation/positions.py --followup` to reproduce [the local distances](positions.json) without further generations. Supply `--folder` for a new follow-up run. This post-run diagnostic uses the nearest preceding matching date or heading in the same prompt. It measures token-index differences from the first letter after any opening bracket to the first byte of the number including its sign. The tokenizer replay checks the full prompt digest and token count first.
