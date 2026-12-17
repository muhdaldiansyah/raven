# Contributing to Raven

Raven is a supervised alpha maintained by one person. Small, checkable contributions are the most useful: a failing example with its expected result, a model compatibility report, a fixture, or a focused fix with a regression test.

## Ways to help

| Contribution | Where | What to include |
| --- | --- | --- |
| **Share a failing example** | [Bug report](https://github.com/muhdaldiansyah/raven/issues/new?template=bug.yml) | Synthetic input, the expected result, what Raven did, and the Raven revision. No code needed. |
| **Report a model** | [Compatibility report](https://github.com/muhdaldiansyah/raven/issues/new?template=compatibility.yml) | The GGUF filename and hash, runtime, context, and which stages worked: load, chat, second turn, cancel, workspace. |
| **Improve a check** | Pull request | A focused change plus a test that fails without it. |
| **Fix the docs** | Pull request | The corrected text and, where it describes behaviour, how you confirmed it. |

Report security problems privately as described in [SECURITY.md](SECURITY.md), never in a public issue.

## Development setup

You need Python 3.12 or later and Git. Plain chat uses the Python standard library and a local llama.cpp runtime. The regression suite can run without any model or runtime.

```bash
git clone https://github.com/muhdaldiansyah/raven.git
cd raven
python3 -B -m unittest discover -s tests
```

This runs the whole suite without a model, internet access or any package installation. Tests that need an optional package (the full terminal UI, Office and PDF support) are skipped with a reason. The full suite includes POSIX terminal tests. On Windows use the portable subset from [the workflow](.github/workflows/regression.yml) in PowerShell.

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = 'tests'
python -S -B run.py --help
python -S -B -m unittest -v test_platform test_entrypoints test_run.InferenceTests test_operation_gate test_context_projection test_alpha_contract test_turn_evidence test_read_validation
```

To also run the skipped tests, install the optional wheels into Raven's private `.raven/` folder. This is the same step continuous integration uses:

```bash
python3 -B -c "from raven.setup.dependencies import _install_dependencies; _install_dependencies()"
python3 -B -m unittest discover -s tests
```

The peer-networking loopback tests also need Iroh. Install it in an isolated virtual environment so it does not touch your system Python:

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r raven/peers/requirements.txt
python -B -m unittest discover -s tests
```

Use the [preservation benchmark](benchmarks/README.md) for matched direct, chat and workspace comparisons with an installed chat GGUF. Submit reviewed JSON with a model report or a focused pull request. For a regression, include both revisions, identical conditions, failing case IDs and the changed outputs. For a new case, explain which failure it distinguishes and how the proposed check could mis-score a valid answer.

Live checks with a model (`tests/measure_turns.py`, `tests/p2p_terminal.py --live-model`) need the installed Default model. They are described in [Benchmarks](docs/BENCHMARKS.md#reproducing-measurements).

## Change guidelines

- Read [Architecture](docs/ARCHITECTURE.md) before changing turn, context or tool code.
- Keep changes small enough to review and revert separately. Keep behaviour-preserving cleanups apart from new behaviour.
- Use the existing `unittest` conventions and add type annotations at module boundaries.
- A behaviour change needs a focused regression test. A prompt or instruction change needs at least one failing example that it fixes, and a note of any example it makes worse.
- Prefer deterministic code to model inference for exact work. Add no dependency without a clear need.
- Never weaken an approval, workspace boundary or verification check to make a test pass.
- Do not commit model weights, runtime binaries, `.raven/` data, logs, or personal files. Use synthetic fixtures.

## Reports without telemetry

Raven has no telemetry. Peer networking and web requests have separate [disclosure rules](docs/SECURITY.md). When you report a problem, describe it with synthetic data, and remove names, paths, hostnames, keys and private content from anything you paste. A report is marked *reproduced* only after the maintainer reruns it independently.

## Decisions and conduct

The maintainer decides merges and which model configurations are recommended. Disagreement about evidence is welcome; settle it with a reproducible example.

Be respectful and assume good faith. Harassment, personal attacks and sharing someone's private information are not accepted in issues, pull requests or discussions. The maintainer may edit, hide or remove such content and block repeat offenders.

## License

Raven is licensed under the [Apache License 2.0](LICENSE). By submitting a contribution you agree that it is provided under the same license (section 5 of the license). Third-party components keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
