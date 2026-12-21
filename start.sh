#!/bin/sh
# Same selection as start.cmd. Only Docker Compose is required on the host.
set -eu
cd "$(dirname "$0")"

device=${1:-auto}
usage() { echo "Usage: sh start.sh [auto|cpu|gpu] [--offline|--setup-qwen]" >&2; exit 2; }
[ "$#" -le 2 ] || usage
case "$device" in
    cpu|gpu|auto) ;;
    *) usage ;;
esac
action=${2:-}
case "$action" in
    "") set -- --build ;;
    --offline) set -- --no-build --pull never ;;
    --setup-qwen)
        docker compose -f compose.local.yaml run --rm -T --no-deps models
        docker compose -f compose.local.yaml run --rm -T --no-deps qwen-models
        export DOCINTEL_QWEN=1
        set -- --build ;;
    *) usage ;;
esac

qwen=
if [ "${DOCINTEL_QWEN:-auto}" = 1 ] || { [ "${DOCINTEL_QWEN:-auto}" = auto ] &&
    [ -s models/qwen3-vl-4b/Qwen3VL-4B-Instruct-Q4_K_M.gguf ] &&
    [ -s models/qwen3-vl-4b/mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf ]; }; then
    qwen=qwen
elif [ "${DOCINTEL_QWEN:-auto}" = auto ]; then
    echo "Qwen belum lengkap. Untuk menyiapkan model dengan internet, jalankan sh ./start.sh $device --setup-qwen"
fi
base() {
    if [ -n "$qwen" ]; then
        docker compose -f compose.local.yaml -f compose.qwen.yaml "$@"
    else
        docker compose -f compose.local.yaml "$@"
    fi
}
gpu() { base -f compose.gpu.yaml "$@"; }
verify_setup() {
    if [ "$action" = --setup-qwen ]; then
        base exec -T api python - qwen < deploy/verify_gpu.py
    fi
}

base up -d --wait --wait-timeout 180 "$@" db api $qwen
if [ "$device" != cpu ]; then
    if gpu run --rm -T --no-deps --pull never gpu-check 2>/dev/null; then
        export DOCINTEL_SELECTION="$device"
        if gpu up -d --wait --wait-timeout 180 "$@" --no-deps worker; then
            echo "DocIntel OCR: GPU (CUDA)"
            verify_setup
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
verify_setup
