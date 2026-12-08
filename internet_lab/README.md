# Internet Harness qualification candidates (001–007)

**NOT_YET_QUALIFIED.** All branches are research candidates; production `run.py` and `install.py` remain unchanged. Stacked PRs isolate each intervention. No tests or empirical results have been executed by the authoring environment.

## Local test commands

From repository root, after checkout of `internet-harness-007-interface`:

```bash
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s internet_lab -p "test_*.py" -v
```

Optional dependencies for component lab only: urllib3 2.x, lxml, defusedxml, Trafilatura (candidate 2.4.0), DDGS 9.16.1. Verify availability and pin full dependency closure before qualification. Missing optional dependency cases may skip, not pass. Windows may need tzdata for ZoneInfo. Use a disposable virtual environment; do not change the production installer yet.

## Model-free baseline

Checkout iteration 001 to use the frozen baseline probe:

```bash
python3 iterations/001-baseline-failure-attribution/probe.py --live --repeat 2 > baseline-001.json
```

## Local Qwen smoke: interface ablation

Install Raven assets as usual, then use the final branch:

```bash
python3 -m internet_lab.interface_eval --arm two --limit 3
python3 -m internet_lab.interface_eval --arm baseline > baseline-interface.json
python3 -m internet_lab.interface_eval --arm two_inferred > inferred-interface.json
python3 -m internet_lab.interface_eval --arm two > two-interface.json
python3 -m internet_lab.interface_eval --arm three > three-interface.json
```

The 12-case development smoke uses a synthetic Nimbus fixture. It starts the existing managed llama-server and sends **no internet requests**. Measure generated tool calls, routing and citation syntax; human claim grading remains null. The baseline arm here is a schema/control approximation, not an exact replay of the production baseline. The inferred-mode arm defaults to web; a qualified routing policy is still needed. The cache cases may be answered after the first fetch because the smoke fixture exposes both facts; this does not establish navigation-required task performance. Full 80-case interface panel and untouched holdout remain outstanding.

## Remaining work

- Complete each component's frozen evaluation corpus, dependency verification, gold grading and all mandatory safety tests. See per-component LIMITATIONS files.
- Iteration 008: bounded orchestration, exact full rendered template token counting, process grants, integration and host resource qualification.
- Iteration 009: full end-to-end held-out, security review, installer/platform qualification and release/rollback decision.

Do not merge to main or enable network fetch in production before qualification. The final branch is a cumulative component lab, not a replacement Raven application.
