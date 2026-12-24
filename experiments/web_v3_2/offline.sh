#!/bin/sh
set -eu
base="$(pwd -P)/experiments/web_v3_2"
(cd "$base/../web_v3_1" && shasum -a 256 -c freeze.sha256)
(cd "$base" && shasum -a 256 -c freeze.sha256)
profile="(version 1)(allow default)(deny network-outbound (remote ip \"*:*\"))
(allow network-outbound (remote ip \"localhost:*\"))
(deny file-read-data (literal \"$base/oracle.json\") (literal \"$base/metadata.json\")
 (literal \"$base/rationale.json\") (literal \"$base/review.json\")
 (literal \"$(pwd -P)/experiments/web_v3/key.json\") (literal \"$(pwd -P)/experiments/web_v3/oracle.json\"))"
/usr/bin/sandbox-exec -p "$profile" python3 -B -m experiments.web_v3_2.runner "$@"
(cd "$base" && shasum -a 256 -c freeze.sha256)
(cd "$base/../web_v3_1" && shasum -a 256 -c freeze.sha256)
