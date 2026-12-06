"""Run each frozen prompt on a freshly admitted server to avoid in-memory reuse.

Every invocation of run() performs its own full preflight, verifies assets, starts
and monitors one owned process, and shuts it down. Stop immediately on any error
or evidence of cached prompt tokens. Session timing excludes server startup;
startups remain in the per-run metadata. Cold-per-request is a separate setup
from a persistent server and must be reported as such.
"""
import json
from pathlib import Path
from run_kapitsa import run


def run_all():
    outcomes = []
    for index in range(16):
        result = run(native_cache=False, prompt_index=index)
        outcomes.append(result)
        if (result.get('outcome') != 'workload_finished_check_results'
                or result.get('calls') != 1 or result.get('cached_tokens') != 0
                or result.get('guard_reason')):
            break
    return outcomes


if __name__ == '__main__':
    print(json.dumps(run_all(), indent=2))
