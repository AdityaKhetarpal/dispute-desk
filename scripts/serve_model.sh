#!/usr/bin/env bash
# Start a free model on this machine with llama.cpp. Usage: scripts/serve_model.sh <gguf url> <sha256>
set -euo pipefail
build=b13866
sha=d08b17a5361a6588b59d56caddc4d4677d2cb86c7857328612577e095db7e243
dir="${MODEL_CACHE:-$HOME/.cache/dispute-desk}"
mkdir -p "$dir" && cd "$dir"
if [ ! -d "llama-$build" ]; then
  curl -fsSL --retry 4 --retry-all-errors -o llama.tgz "https://github.com/ggml-org/llama.cpp/releases/download/$build/llama-$build-bin-ubuntu-x64.tar.gz"
  echo "$sha  llama.tgz" | sha256sum -c -
  tar xzf llama.tgz
fi
if [ ! -f "$2.gguf" ]; then
  curl -fsSL --retry 4 --retry-all-errors -o part.gguf "$1"
  echo "$2  part.gguf" | sha256sum -c -
  mv part.gguf "$2.gguf"
fi
LD_LIBRARY_PATH="$PWD/llama-$build" nohup "./llama-$build/llama-server" -m "$2.gguf" --jinja --port 8099 -c 16384 -np 1 -t "$(nproc)" > server.log 2>&1 &
for _ in $(seq 120); do curl -fs localhost:8099/health > /dev/null && exit 0; sleep 1; done
tail -20 server.log; exit 1
