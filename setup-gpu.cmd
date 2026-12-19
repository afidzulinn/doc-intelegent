@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1
set "stack=-f compose.local.yaml -f compose.qwen.yaml -f compose.gpu.yaml"
if not "%~2"=="" goto usage
if not "%~1"=="" if not "%~1"=="--offline" if not "%~1"=="--check" goto usage
docker compose %stack% config --quiet || goto failed
if "%~1"=="--check" goto verify
if "%~1"=="--offline" goto probe
docker compose %stack% build api || goto failed
:probe
docker compose %stack% run --rm -T --no-deps --pull never gpu-check
if errorlevel 1 (
    echo CUDA tidak tersedia. Periksa Docker dan driver NVIDIA di docs/instalasi-gpu.md. 1>&2
    goto failed
)
if "%~1"=="--offline" goto offline
docker compose %stack% run --rm -T --no-deps models || goto failed
docker compose %stack% run --rm -T --no-deps qwen-models || goto failed
docker compose %stack% build worker || goto failed
docker compose %stack% pull db qwen || goto failed
goto launch
:offline
docker compose %stack% run --rm -T --no-deps --pull never verify-models || goto failed
:launch
set "DOCINTEL_QWEN=1"
call .\start.cmd gpu --offline
if errorlevel 1 goto failed
:verify
docker compose %stack% exec -T api python - api < deploy\verify_gpu.py || goto failed
docker compose %stack% exec -T worker python - worker < deploy\verify_gpu.py || goto failed
docker compose %stack% port api 8080 || goto failed
popd
exit /b 0
:usage
echo Usage: setup-gpu.cmd [--offline^|--check] 1>&2
:failed
popd
exit /b 1
