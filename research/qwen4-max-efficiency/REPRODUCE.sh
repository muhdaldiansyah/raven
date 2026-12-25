#!/bin/sh
# Offline comparison. Installed, verified Ora and Apple developer tools required.
set -eu
cd "$(dirname "$0")"
test "$(uname -s)" = Darwin
test "$(uname -m)" = arm64
mkdir -p raw reports environment
clang -framework Foundation environment/thermal.m -o environment/thermal
id=$(date +rep%Y%m%d%H%M%S)
caffeinate -i python3 -B bench.py "${id}a:20:base:48" "${id}b:20:m1:48" "${id}c:20:m1:48" "${id}d:20:base:48"
python3 -B summarize.py | grep "^$id"
python3 -B recheck.py | grep "^$id"
python3 - "$id" <<'PY'
import json,sys
runs=json.load(open('reports/client.json'))
for k in 'abcd':
    x=runs[sys.argv[1]+k]
    if x['count']!=2 or x['mismatch']:sys.exit('incomplete or stream count mismatch')
PY
