## What changes and why

<!-- One or two sentences. Link the issue or failing example this addresses. -->

## Evidence

- [ ] `python3 -B -m unittest discover -s tests` passes locally (note skipped optional tests if any)
- [ ] A test fails without this change and passes with it, or the change is documentation only
- [ ] Live checks run, if behaviour with a model changed (model, runtime, OS, result):

## Safety and privacy

- [ ] No approval, workspace boundary or verification check was weakened
- [ ] No model weights, runtime binaries, `.raven/` data, logs or personal data are included
- [ ] User-facing behaviour changes are reflected in `README.md` or `docs/`
