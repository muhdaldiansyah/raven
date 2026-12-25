#!/bin/sh
set -eu
python3 update.py 13 'MTP costs, pair confirmation, real retrieval, prefill reversal' independent
caffeinate -i python3 -B bench.py   heat:20:base:48 ctrlm:20:m1:48 timed:20:timed:48 ctrlm2:20:m1:48   pp1:20:off:32:transfer pp2:20:base:32:transfer pp3:20:base:32:transfer pp4:20:off:32:transfer   u1:20:latest:48 u2:20:newmtp:48 u3:20:newmtp:48 u4:20:latest:48   qd:20:combo:48:quality deep:20:base:24:retrieval:16384
