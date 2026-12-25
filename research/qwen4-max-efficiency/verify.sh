#!/bin/sh
set -eu
cd "$(dirname "$0")"
shasum -a 256 -c quality.sha
python3 -B checks.py
python3 -B summarize.py >/dev/null
python3 -B analysis.py >/dev/null
python3 -B compare.py
python3 -B repeat.py >reports/repeat.txt
python3 -B audit.py >reports/independent.txt
python3 -B quality.py >reports/quality.txt
python3 -B profiles/mtp_cost.py >reports/mtp.txt
python3 -B profiles/critical.py raw/gpu.tsv |cmp - profiles/gpu.jsonl
python3 -B profiles/critical.py raw/split.tsv |cmp - profiles/critical.jsonl
python3 -B benchmarks/routing_verify.py |cmp - reports/routing-check.txt
python3 -B benchmarks/stream_summary.py raw/stream.csv raw/stream_reverse.csv |cmp - reports/stream.txt
python3 -B session_report.py
python3 -B results.py
python3 -B table.py >reports/table.md
