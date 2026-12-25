#!/bin/sh
set -eu
python3 update.py 9 'GPU timeline, cache, stock upstream, context and memory' quality sustained
caffeinate -i python3 -B bench.py gpu:26:gpu:48 cache0:40:allcpu:48 cache:40:cache:48 latest:20:latest:48 nm:20:newmtp:48 df:20:df:48 mem:20:mem:96 memcpu:40:mem:96 c2:20:base:48:base:2048 c8:20:base:48:base:8192 c16:20:base:48:base:16384
