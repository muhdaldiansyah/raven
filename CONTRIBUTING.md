# Contributing to Raven

Bug reports and focused contributions are welcome. Please include the OS, architecture, Python version, model and runtime version, steps to reproduce, and expected versus observed behavior. Do not include credentials, private prompts or personal paths.

Read the [design principles](docs/design.md) and [development guide](AGENTS.md) first. Prefer small changes with a clear user benefit. Keep feature work separate from behavior-preserving refactors.

Prepare the workspace-local test dependencies and run the regression suite:

```sh
python3 -B -c "from raven.setup.dependencies import _install_tui, _install_search; _install_tui(); _install_search()"
python3 -B -m unittest discover -s tests -v
```

The dependency preparation requires internet access. Mocked tests do not qualify real inference, terminal behavior or hardware support. Do not commit models, binaries, generated state or personal data.
