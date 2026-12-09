# Design principles

There is always a better way to understand.

Raven is a local terminal assistant, not a model marketplace, background agent or general-purpose orchestration platform.

| Principle | Engineering acceptance criteria |
| --- | --- |
| Minimal | Each active feature has a demonstrated user benefit; preserve simple entry points and avoid unnecessary dependencies. |
| Confident | Explain what the product does directly; use consistent model labels and qualify unsupported claims. |
| Professional | Preserve bounded execution, predictable failures, transactional model switching, regression tests and clean shutdown. |
| Practical | A fresh install and first conversation work without an API key; commands and hardware limitations are discoverable. |
| Transparent | Distinguish local inference from external retrieval, observed results from estimates, and verified hardware from intended support. |

Do not use line counts or a subjective score as a release gate. A feature is not ready simply because a mocked test passes. Security, privacy, legal and essential functional blockers must be resolved regardless of any aggregate score.

See the [development guide](../AGENTS.md) and [release checklist](release-checklist.md).
