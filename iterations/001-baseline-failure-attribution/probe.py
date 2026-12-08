"""Research-only baseline probe for Raven Internet Harness v1, iteration 001.

Run from the repository root:
    python3 iterations/001-baseline-failure-attribution/probe.py
    python3 iterations/001-baseline-failure-attribution/probe.py --live

Without --live, no web search is initiated. With --live, the printed public
queries are sent to the existing DDGS worker. JSON is written to stdout;
redirect it to a local file if a receipt is desired. No model server starts.
This is a first checkpoint, not the complete 100-case qualification protocol.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import inspect
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
BASE = "863f91931101705e5d1fa62b59281f3346ead74a"
BASE_PATHS = ("run.py", "install.py", "README.md", "tests")


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, timeout=15
    ).strip()


def assert_frozen_baseline() -> dict:
    head = git("rev-parse", "HEAD")
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", BASE, head],
        cwd=ROOT, check=True, timeout=15,
    )
    subprocess.run(
        ["git", "diff", "--quiet", BASE, "--", *BASE_PATHS],
        cwd=ROOT, check=True, timeout=15,
    )
    if git("ls-files", "--others", "--exclude-standard", "--", *BASE_PATHS):
        raise RuntimeError("Untracked files in frozen baseline paths")
    return {
        "baseline_commit": BASE,
        "head": head,
        "production_paths_unchanged": True,
        "run_sha256": hashlib.sha256((ROOT / "run.py").read_bytes()).hexdigest(),
        "installer_sha256": hashlib.sha256((ROOT / "install.py").read_bytes()).hexdigest(),
    }


def offline_tests() -> dict:
    start = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "count": None,
                "elapsed_seconds": round(time.monotonic() - start, 3)}
    log = result.stdout + "\n" + result.stderr
    counts = re.findall(r"^Ran (\d+) tests? in ", log, flags=re.MULTILINE)
    skipped = re.search(r"\bskipped=(\d+)\b", log)
    return {
        "status": "pass" if result.returncode == 0 and counts and int(counts[-1]) > 0 else "fail",
        "exit_code": result.returncode,
        "count": int(counts[-1]) if counts else None,
        "skipped": int(skipped.group(1)) if skipped else 0,
        "elapsed_seconds": round(time.monotonic() - start, 3),
        "log": log,
    }


def build_cases(news_logged_query: str | None) -> list[dict]:
    # The exact general-news query is not in the architecture specification.
    # Never promote a reconstructed string to a historical log.
    cases = [
        {"id": "HN-LOGGED", "pair": "HN", "arm": "logged",
         "query": "Hacker News top stories today December 8 2026"},
        {"id": "HN-ORACLE", "pair": "HN", "arm": "human_candidate",
         "query": "Hacker News top stories December 8 2026"},
        {"id": "NEWS-ORACLE", "pair": "NEWS", "arm": "human_candidate",
         "query": "news headlines December 8 2026"},
    ]
    if news_logged_query is not None:
        cases.append({"id": "NEWS-LOGGED", "pair": "NEWS", "arm": "owner_supplied",
                      "query": news_logged_query})
    return cases


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def provider_manifest(raven) -> dict:
    data = {
        "expected_version": raven._SEARCH_VERSION,
        "backend": raven._SEARCH_BACKEND,
        "region": raven._SEARCH_REGION,
        "safesearch": raven._SEARCH_SAFESEARCH,
        "max_results": raven._SEARCH_MAX_RESULTS,
        "http_timeout_seconds": raven._SEARCH_HTTP_TIMEOUT,
        "worker_deadline_seconds": raven._SEARCH_DEADLINE_SECONDS,
        "mode": "text",
        "installed_version": None,
        "text_signature": None,
        "news_signature": None,
        "actual_backend": "unknown",
        "upstream_requests": "unknown",
    }
    directory = raven.local_path(raven._SEARCH_DIR)
    sys.path.insert(0, str(directory))
    try:
        import ddgs
        data["installed_version"] = getattr(ddgs, "__version__", None)
        data["module_path"] = str(getattr(ddgs, "__file__", ""))
        data["text_signature"] = str(inspect.signature(ddgs.DDGS.text))
        data["news_signature"] = str(inspect.signature(ddgs.DDGS.news))
    except (ImportError, AttributeError, OSError, ValueError, TypeError):
        data["inspection"] = "unavailable"
    finally:
        sys.path.pop(0)
    return data


def live_probe(raven, cases: list[dict], repeat: int) -> list[dict]:
    # Use the real frozen Raven adapter, not an alternative DDGS client.
    # Never send an unvalidated owner-supplied query.
    for case in cases:
        query = case["query"]
        if not query.strip() or len(query) > raven._SEARCH_MAX_QUERY_CHARS:
            raise ValueError("Invalid public query fixture")
        if any(ord(c) < 32 or ord(c) == 127 for c in query):
            raise ValueError("Control character in public query fixture")
        if raven._privacy_block_reason(query) is not None:
            raise ValueError("Public query fixture failed baseline privacy guard")
    results = []
    for block in range(repeat):
        order = cases if block % 2 == 0 else list(reversed(cases))
        for case in order:
            started = utc_now()
            clock = time.monotonic()
            evidence = raven._execute_web_search(case["query"])
            row = {
                **case,
                "block": block + 1,
                "started_at_utc": started,
                "elapsed_seconds": round(time.monotonic() - clock, 3),
                "status": evidence.status,
                "result_count": len(evidence.results),
                "results": list(evidence.results),
                "source_map": evidence.source_map,
                "provider_invocations": 0 if evidence.status == "privacy_blocked" else "at_most_one",
                "actual_backend": "unknown",
                "upstream_requests": "unknown",
                "relevance_grade": None,
                "temporal_eligibility_grade": None,
            }
            results.append(row)
            if evidence.status in {"rate_limited", "privacy_blocked"}:
                return results
            time.sleep(2)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="Explicitly permit fixed public DDGS queries")
    parser.add_argument("--repeat", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--news-logged-query",
                        help="Exact public general-news query from the original log")
    args = parser.parse_args()
    if args.news_logged_query is not None and not args.live:
        parser.error("--news-logged-query requires --live")
    receipt = {
        "iteration": "001",
        "verdict": "INSUFFICIENT_EVIDENCE",
        "started_at_utc": utc_now(),
        "environment": {"python": platform.python_version(),
                        "os": platform.system(), "architecture": platform.machine()},
        "manifest": None,
        "offline_tests": None,
        "provider": None,
        "live_rows": [],
        "missing": ["100-case development corpus", "independent relevance and temporal grading",
                    "explicit backend controls", "exact model/runtime artifact receipt",
                    "model routing and grounding attribution", "upstream issue verification"],
    }
    if args.news_logged_query is None:
        receipt["missing"].append("exact general-news logged query")
    exit_code = 1
    try:
        receipt["manifest"] = assert_frozen_baseline()
        receipt["offline_tests"] = offline_tests()
        if receipt["offline_tests"]["status"] != "pass":
            receipt["blocked"] = "baseline offline tests failed or timed out"
        else:
            sys.path.insert(0, str(ROOT))
            import run as raven
            receipt["provider"] = provider_manifest(raven)
            if not args.live:
                receipt["blocked"] = "live probing not requested"
            elif receipt["provider"]["installed_version"] != raven._SEARCH_VERSION:
                receipt["blocked"] = "pinned DDGS dependency missing or mismatched"
            else:
                receipt["live_rows"] = live_probe(
                    raven, build_cases(args.news_logged_query), args.repeat
                )
                receipt["blocked"] = "manual grading and remaining controls required"
                exit_code = 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        receipt["blocked"] = type(error).__name__
    finally:
        receipt["finished_at_utc"] = utc_now()
        print(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
