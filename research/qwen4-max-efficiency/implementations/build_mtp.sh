#!/bin/sh
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
git -C "$1" archive 7b923e60af99239b876f33c192b736623ab573cf ggml/include include src | tar -x -C "$d"
clang++ -std=c++17 -Wall -O2 -dynamiclib implementations/mtp.cpp -I"$d/include" -I"$d/ggml/include" -I"$d/src" -L"$2" -lllama -Wl,-rpath,"$2" -o profiles/mtp.dylib
