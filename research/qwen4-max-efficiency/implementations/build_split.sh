#!/bin/sh
set -eu
src=$1
bin=$2
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
git -C "$src" archive 7b923e60af99239b876f33c192b736623ab573cf ggml/include ggml/src/ggml-backend-impl.h | tar x -C "$d"
mkdir -p profiles
clang++ -std=c++17 -dynamiclib -O2 -Wall -I"$d/ggml/include" -I"$d/ggml/src" implementations/split.cpp -L"$bin" -lggml-base -o profiles/split.dylib
git -C "$src" show 7b923e60af99239b876f33c192b736623ab573cf:ggml/src/ggml-metal/ggml-metal-context.m |
  sed -n '/^#define GGML_METAL_MAX_COMMAND_BUFFERS/,/^struct ggml_metal {$/p; /^    char name\[128\];$/,/^};$/p' > "$d/context.h"
clang++ -std=c++17 -dynamiclib -O2 -Wall -I"$d" -I"$d/ggml/include" -I"$d/ggml/src" -x objective-c++ implementations/split.cpp -L"$bin" -lggml-base -framework Metal -framework Foundation -o profiles/gpu.dylib
