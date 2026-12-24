#!/bin/sh
set -eu
clang -O2 -Wall -Wextra -Werror -dynamiclib -Wl,-install_name,@rpath/v33.dylib \
    experiments/web_v3_3/tap.c -Lbin/llama-b13368 -lllama -o "$1/tap.dylib"
shasum -a 256 "$1/tap.dylib"
