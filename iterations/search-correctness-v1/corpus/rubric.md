# Grading Rubric — Search Correctness v1

Per-hit labels (blind to provider):
- `IRRELEVANT` — does not concern topic
- `TOPICAL_ONLY` — topic matches, intent not addressed
- `PARTIALLY_RELEVANT` — addresses part of need but missing key entity/constraint
- `INTENT_RELEVANT` — addresses actual entity/relationship/constraint
- `SUFFICIENT_EVIDENCE` — snippet contains enough to support answer or primary source fetchable to obtain it
- `UNDETERMINED` — snippet insufficient to judge, needs fetch

Levels:
L1 transport, L2 normalization, L3 topical, L4 intent, L5 temporal, L6 sufficiency, L7 factual.

Temporal classification per hit: within, outside, ambiguous, conflicting, undated, not_applicable.
Joint requirement: same evidence must satisfy both intent and freshness; separate hits do not combine.

Gold labels frozen before seeing candidate results; author does not silently relabel.
Independent evaluator blind to provider where practical. If independent grading unavailable, report INSUFICIENT_EVIDENCE for factual support.
