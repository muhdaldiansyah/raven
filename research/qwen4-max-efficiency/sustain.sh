#!/bin/sh
set -eu
python3 update.py 12 'paired ABCCBA, plus adaptive and KV/CPU ablations' review
caffeinate -i python3 -B bench.py   toolA:20:base:128:native toolB:20:m1:128:native prime:20:base:48 adapt:20:adapt:48 comb:20:combo:48 eco:20:eco:48   nos:20:nocp:32:prefix   la:20:base:128:long lb:20:m1:128:long lc:16:m1:128:long   ld:16:m1:128:long le:20:m1:128:long lf:20:base:128:long
