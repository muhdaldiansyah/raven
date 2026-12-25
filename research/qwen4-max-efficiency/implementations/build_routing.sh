#!/bin/sh
# Offline build given an existing clone of ggml-org/llama.cpp, b13368 binary dir,
# and an output directory. Run from the research directory.
set -eu
src=$1
bin=$2
out=$3
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
git -C "$src" archive 7b923e60af99239b876f33c192b736623ab573cf ggml/include | tar x -C "$d"
mkdir -p "$out"
clang++ -std=c++17 -Wall -O2 -dynamiclib implementations/routing.cpp -I"$d/ggml/include" -L"$bin" -lggml-base -Wl,-rpath,"$bin" -o "$out/routes.dylib"
clang++ -std=c++17 -O2 -Wall -fobjc-arc -framework Metal -framework Foundation implementations/stream.mm -o "$out/stream"
