@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1
set "mode=auto"
if /i "%~1"=="cpu" set "mode=cpu"
if /i "%~1"=="gpu" set "mode=gpu"
if not "%~1"=="" if /i not "%~1"=="%mode%" goto usage
set "build=--build"
if not "%~3"=="" goto usage
if /i "%~2"=="--offline" set "build=--no-build --pull never"
if not "%~2"=="" if /i not "%~2"=="--offline" if /i not "%~2"=="--setup-qwen" goto usage
set "base=-f compose.local.yaml"
if /i "%~2"=="--setup-qwen" (
    docker compose %base% run --rm -T --no-deps models || goto failed
    docker compose %base% run --rm -T --no-deps qwen-models || goto failed
    set "DOCINTEL_QWEN=1"
)
set "qwen="
if not defined DOCINTEL_QWEN set "DOCINTEL_QWEN=auto"
if "%DOCINTEL_QWEN%"=="1" set "qwen=qwen"
if /i "%DOCINTEL_QWEN%"=="auto" if exist models\qwen3-vl-4b\Qwen3VL-4B-Instruct-Q4_K_M.gguf if exist models\qwen3-vl-4b\mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf set "qwen=qwen"
if defined qwen set "base=%base% -f compose.qwen.yaml"
if not defined qwen if /i "%DOCINTEL_QWEN%"=="auto" echo Qwen belum lengkap. Untuk menyiapkan model dengan internet, jalankan start.cmd %mode% --setup-qwen
set "gpu=%base% -f compose.gpu.yaml"
set "up=up -d --wait --wait-timeout 180"

docker compose %base% %up% %build% db api %qwen%
if errorlevel 1 goto failed
set "DOCINTEL_SELECTION=%mode%"
if "%mode%"=="cpu" goto cpu
docker compose %gpu% run --rm -T --no-deps --pull never gpu-check 2>nul
if errorlevel 1 (
    set "DOCINTEL_SELECTION=gpu_unavailable"
    goto fallback
)
docker compose %gpu% %up% %build% --no-deps worker
if not errorlevel 1 (
    echo DocIntel OCR: GPU ^(CUDA^)
    goto done
)
set "DOCINTEL_SELECTION=gpu_start_failed"

:fallback
if "%mode%"=="gpu" (
    echo GPU: %DOCINTEL_SELECTION%. Periksa dukungan CUDA di Docker. 1>&2
    goto failed
)
echo DocIntel OCR: %DOCINTEL_SELECTION%. Menggunakan CPU.
:cpu
docker compose %base% %up% --no-build --pull never --no-deps worker
if errorlevel 1 goto failed
echo DocIntel OCR: CPU
:done
if /i "%~2"=="--setup-qwen" (
    docker compose %base% exec -T api python - qwen < deploy\verify_gpu.py || goto failed
)
popd
exit /b 0
:usage
echo Usage: start.cmd [auto^|cpu^|gpu] [--offline^|--setup-qwen] 1>&2
:failed
popd
exit /b 1
