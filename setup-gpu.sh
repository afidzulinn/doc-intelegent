#!/bin/sh
# Strict installation on an NVIDIA host. Do not change the host's Docker or driver configuration.
set -eu
cd "$(dirname "$0")"
usage() { echo "Usage: sh ./setup-gpu.sh [--offline|--check]" >&2; exit 2; }
[ "$#" -le 1 ] || usage
mode=${1:-}
case "$mode" in
    ""|--offline|--check) ;;
    *) usage ;;
esac
stack() { docker compose -f compose.local.yaml -f compose.qwen.yaml -f compose.gpu.yaml "$@"; }
stack config --quiet
if [ "$mode" != --check ]; then
    if [ -z "$mode" ]; then
        stack build api
    fi
    stack run --rm -T --no-deps --pull never gpu-check || {
        echo "CUDA tidak tersedia. Periksa Docker dan driver NVIDIA di docs/instalasi-gpu.md." >&2
        exit 1
    }
    if [ -z "$mode" ]; then
        stack run --rm -T --no-deps models
        stack run --rm -T --no-deps qwen-models
        stack build worker
        stack pull db qwen
    else
        stack run --rm -T --no-deps --pull never verify-models
    fi
    DOCINTEL_QWEN=1 sh ./start.sh gpu --offline
fi
stack exec -T api python - api < deploy/verify_gpu.py
stack exec -T worker python - worker < deploy/verify_gpu.py
stack port api 8080
