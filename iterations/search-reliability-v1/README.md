# iterations/search-reliability-v1 — reproducibility note

`.gitignore` keeps `/iterations/*` ignored **except** this directory
(`/iterations/search-reliability-v1/**`). That exception is intentional:
sanitized artifacts for this qualification are tracked so provenance
(base commit, candidate commit, dependency versions, exact commands) is
preserved. No credentials, sensitive queries, or personal information are
committed; corpus uses only public queries. Sealed held-out corpora
(`docs/github-guard-eval/sealed*`, `iterations/009-integrated/holdout*`)
remain sealed and unused.

Reproduce:

```bash
PYTHONPATH=.raven/search-9.16.1:.:$PYTHONPATH python3 iterations/search-reliability-v1/reproduction_scripts/run_search_qualification.py --limit 60 --arm S0,S4
python3 -B -m unittest discover -s tests
```
