# Codex Cloud functional smoke

This is the first scan smoke. The [follow-up diagnostics](findings.md) include a completed ECMA-404 comparison and a hybrid diagram run.

Ran on Linux x86_64 with four CPU threads, llama.cpp b13041 (56354d960), Qwen3.5-4B Q4_K_M, the pinned Q8_0 image projector and an effective 32,768-token context. Harness revision `d8542f1`. The assets passed the pinned SHA-256 checks.

Development case JK2 asked for the handwritten box number on the cover sheet of NARA record 104-10004-10143. Both arms selected physical pages 1 and 2. Both pages have no extractable text.

| Arm | Observed answer | Preflight / reported input tokens | Time to first visible text | Total time |
| --- | --- | --- | --- | --- |
| B · Structured text | Correctly reported a lack of evidence in the supplied text. Did not recover the answer. | 178 / 178 | 6.53 s | 18.26 s |
| C · Vision | Recovered “Box 8” and located it at the bottom left of physical PDF page 1. | 3,162 / 3,162 | 219.85 s | 232.85 s |

The runtime reached 6.33 GiB sampled peak RSS across this run. This includes the loaded projector. No text-only process memory comparison was performed.

Reproduce the scan smoke with the installed assets:

```sh
python3 -B benchmarks/document_understanding/run.py --runtime llama.cpp --threads 4 \
  --projector .raven/document-understanding/mmproj-Qwen3.5-4B-Q8_0.gguf \
  --document 104-10004-10143 --case JK2 --arms BC \
  --out benchmarks/document_understanding/runs/linux-scan-jk2-repeat
```

The separate ECMA-404 smoke was interrupted during the baseline arm after several model requests and before a final answer. No hybrid or streaming cancellation qualification result was collected. The completed scan run demonstrates local image ingestion, count parity and one grounded image answer. MacBook M2 performance, Kapitsa, and held-out quality remain open.
