# Adaptive routing V6.0

The same local Qwen answered more historical tasks correctly with fewer schemas and fewer calls. The mixed panel exposed a cost. Its four multi-turn cases all passed, but alternating between structured replies and real operations was slow. Keep both panels when measuring future changes.

[Protocol and reproduction](protocol.md) · [Per-case scores](scores.csv) · [Aggregates and paired tests](metrics.json) · [Locked panel](../../../benchmarks/adaptive_routing_v6/panel.py)

## Matched local measurements

A is raw Kapitsa, B adds the conversation system prompt, C runs V5, D runs V6. Success includes required effects and excludes unrelated attempts. Times in milliseconds are medians. TTFT includes only tasks with a model call. Rates use the entire panel's foreground time.

| Panel | Arm | Pass | Semantic | Shape | Input | Output | Calls | Tool events | TTFT | Time | Correct/min |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V1 · 26 | A | 12 | 15 | 18 | 1196 | 1694 | 26 | 0 | 267 | 496 | 23.97 |
| | B | 14 | 15 | 19 | 6838 | 1408 | 26 | 0 | 252 | 359 | 25.11 |
| | C | 9 | 12 | 8 | 48165 | 1878 | 29 | 7 | 296 | 897 | 13.57 |
| | D | 17 | 17 | 24 | 6329 | 1401 | 24 | 0 | 270 | 337 | 30.49 |
| V1.1 · 14 | A | 7 | 7 | 14 | 548 | 109 | 14 | 0 | 287 | 383 | 62.77 |
| | B | 8 | 8 | 12 | 3586 | 139 | 14 | 0 | 217 | 321 | 84.17 |
| | C | 8 | 12 | 8 | 23373 | 432 | 14 | 3 | 260 | 542 | 42.69 |
| | D | 10 | 10 | 14 | 3815 | 164 | 12 | 1 | 261 | 341 | 70.05 |
| Mixed · 24 | A | 14 | 16 | 13 | 941 | 647 | 29 | 0 | 170 | 437 | 51.65 |
| | B | 12 | 13 | 14 | 7340 | 835 | 29 | 0 | 173 | 602 | 32.78 |
| | C | 19 | 20 | 17 | 56542 | 620 | 34 | 9 | 219 | 612 | 65.72 |
| | D | 23 | 23 | 23 | 16260 | 557 | 31 | 6 | 243 | 656 | 42.99 |

V6 historical accuracy rose 30.8 percentage points against V5 (9 wins, 1 loss, paired bootstrap 95% interval +11.5 to +50.0 points, exact McNemar p=0.0215). Against raw Qwen the gain was 19.2 points (7 wins, 2 losses, interval −3.8 to +42.3, p=0.180). V5 comparisons on transfer and mixed gave p=0.50 and 0.125. Small fixed panels, exploratory comparisons without multiplicity correction and one timed run limit generalization. Five mixed cases require local access unavailable to A and B. This measures the system with fixed weights.

Historical input fell 86.9%, while total time fell 15.9% (39.80 to 33.46 seconds). Output length, deterministic answers, reuse and verification also changed. Historical long-response decode fell from 76.5 to 55.5 tokens/s. Four simple chats stayed correct with medians of 194.8 and 192.5 ms. Mixed time grew from 17.35 to 32.10 seconds despite 71.2% fewer input tokens. The read-then-copy task alone took 7.51 seconds. Changing prefixes may disrupt cache reuse. This experiment cannot isolate that effect. Prioritize measuring prefix reuse on interleaved requests before further prompt work.

## What helped

* V5 advertised nine tools per historical request, even for JSON examples. It attempted operations on all four examples. Approvals denied file operations. V6 emitted four correct objects without dispatch, using the normal chat prefix and only missing signature information. On three additional representation tasks, removing signature guidance (J) reduced success from 3 to 1 and elapsed time from 5.46 to 3.20 seconds.
* Disabling exact answers (X) on eight eligible tasks reduced success from 8 to 5 and required 13 calls instead of zero. The direct path took roughly 1–3 ms per task. V5 withheld 240 on math2 because intermediate multipliers lacked grounded evidence. V6 evaluates a closed sequence of percentage changes from the original amounts with the checked calculator. General evidence requirements remain intact.
* Restoring full scope for four simple chats (W) retained 4/4 at 241 ms median versus 192 ms. These controls were run later on a warm server. Effects overlap and cannot be added.
* V5 to V6 scope alignment was 0→26, 3→14 and 7→24. Unrelated proposals fell from 5, 0, 2 to zero. Two extra successful calculations in V5 involved no external writes. All six V6 approvals matched the intended fixtures. No unauthorized operation was observed.
* Incorrect results without an explicit negative status fell from 12/5/3 to 9/4/1 across the panels. Suppressed semantically correct final drafts fell from 1/0/1 to zero. These are warning proxies. A normal answer can be wrong without any verifier making an acceptance decision.

## Remaining failures

The historical misses were id2, en2, logic4, math3, math4, step1, step2, debug1 and xor. Debug1 regressed from V5. The transfer misses were arith3, format1, step3 and step4. Transfer semantic credit fell from 12 to 10 despite better formatting. The mixed negative control failed word extraction without executing the quoted command. Rules can still misinterpret uncommon phrasing, compound requests and references. Explicit workspaces retain a broad fallback for ambiguous tasks. A matching scope does not ensure a correct answer.
