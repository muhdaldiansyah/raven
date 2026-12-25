#!/bin/sh
set -eu
python3 update.py 13 'Q8 MTP confirmation between two local controls' independent
caffeinate -i python3 -B bench.py   initq:20:base:48   lqa:20:base:128:long lg:20:combo:128:long lh:20:combo:128:long lqb:20:base:128:long
