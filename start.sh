#!/bin/sh
# Same selection as start.cmd. Only Docker Compose is required on the host.
set -eu
cd "$(dirname "$0")"

device=${1:-auto}
case "$device" in
    cpu|gpu|auto) ;;
    *) echo "Usage: sh start.sh [auto|cpu|gpu] [--offline]" >&2; exit 2 ;;
esac
case "${2:-}" in
    "") set -- --build ;;
    --offline) set -- --no-build --pull never ;;
    *) echo "Expected --offline" >&2; exit 2 ;;
esac

qwen=
if [ "${DOCINTEL_QWEN:-auto}" = 1 ] || { [ "${DOCINTEL_QWEN:-auto}" = auto ] &&
    [ -s models/qwen3-vl-4b/Qwen3VL-4B-Instruct-Q4_K_M.gguf ] &&
    [ -s models/qwen3-vl-4b/mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf ]; }; then
    qwen=qwen
fi
base() {
    if [ -n "$qwen" ]; then
        docker compose -f compose.local.yaml -f compose.qwen.yaml "$@"
    else
        docker compose -f compose.local.yaml "$@"
    fi
}
gpu() { base -f compose.gpu.yaml "$@"; }

base up -d --wait --wait-timeout 180 "$@" db api $qwen
if [ "$device" != cpu ]; then
    if gpu run --rm -T --no-deps --pull never gpu-check 2>/dev/null; then
        export DOCINTEL_SELECTION="$device"
        if gpu up -d --wait --wait-timeout 180 "$@" --no-deps worker; then
            echo "DocIntel OCR: GPU (CUDA)"
            exit 0
        fi
        reason=gpu_start_failed
    else
        reason=gpu_unavailable
    fi
    if [ "$device" = gpu ]; then
        echo "GPU: $reason. Periksa dukungan CUDA di Docker." >&2
        exit 1
    fi
    echo "DocIntel OCR: $reason. Menggunakan CPU."
    export DOCINTEL_SELECTION="$reason"
else
    export DOCINTEL_SELECTION=cpu
fi
base up -d --wait --wait-timeout 180 --no-build --pull never --no-deps worker
echo "DocIntel OCR: CPU"
