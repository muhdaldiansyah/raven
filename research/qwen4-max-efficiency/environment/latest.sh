#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir b13710
curl -fLsS https://github.com/ggml-org/llama.cpp/releases/download/b13710/llama-b13710-bin-macos-arm64.tar.gz -o b13710.tar.gz
echo 'b7230e12bf630c17c6a152aed77c5c9f9e2e154203013c0e54d5c1be7febb55d  b13710.tar.gz' | shasum -a 256 -c -
tar -xzf b13710.tar.gz -C b13710 --strip-components 1
./b13710/llama-server --version
