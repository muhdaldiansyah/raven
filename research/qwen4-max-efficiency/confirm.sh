#!/bin/sh
set -eu
shasum -a 256 -c quality.sha
python3 update.py 11 'quality and context' sustained review
caffeinate -i python3 -B bench.py c32:20:base:48:base:32768 app:20:base:512:raven qa:20:base:48:quality qb:20:m1:48:quality qc:16:m1:48:quality
python3 quality.py >reports/quality.txt
