#!/bin/bash
set -eu
base="$(pwd -P)/experiments"
check(){
 for dir in web_v3_1 web_v3_2 web_v3_3; do
   (cd "$base/$dir" && shasum -a 256 -c freeze.sha256 >/dev/null)
 done
}
profile='(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))'
for path in "$base"/web_v3*/{oracle,key,metadata,rationale,review}.json "$base"/web_v3{,_1,_2}/results; do
 profile="$profile (deny file-read-data (subpath \"$path\"))"
done
check
/usr/bin/sandbox-exec -p "$profile" python3 -B -m experiments.web_v3_3.runner "$@"
check
