#!/bin/sh
set -eu
exec /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' python3 -B -m experiments.web_v3_1."$@"
