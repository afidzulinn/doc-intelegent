"""Provision official Qwen weights once, separate from the offline worker."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import time
import urllib.request

REVISION = "1cd86afb9a95c410a6038ab3b40d8b578c892266"
URL = f"https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/{REVISION}/"
ARTIFACTS = {
    "Qwen3VL-4B-Instruct-Q4_K_M.gguf": (2497281664, "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a"),
    "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf": (453974304, "30ba2c7dd3127a4561b6cba9d13d0f711c91bdb38742e2f56d73c8cb596bd06d"),
}
DIRECTORY = Path(__file__).resolve().parents[1] / "models" / "qwen3-vl-4b"


def verify(path: Path, size: int, expected: str) -> None:
    with path.open("rb") as stream:
        if path.stat().st_size != size or hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Integrity check failed for {path.name}. Preserve the file for inspection.")


CHUNK = 8 * 1024 * 1024


def part(name: str, size: int, start: int) -> bytes:
    end = min(start + CHUNK, size) - 1
    req = urllib.request.Request(URL + name + "?download=true", headers={"Range": f"bytes={start}-{end}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=65) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                    raise OSError("Unexpected byte range")
                data = response.read(end - start + 1)
                if len(data) == end - start + 1:
                    return data
        except (OSError, HTTPException) as exc:
            if attempt == 3:
                raise SystemExit(f"Download failed for {name} at {start}: {type(exc).__name__} {getattr(exc, 'code', '')}") from None
        time.sleep(2 ** attempt)
    raise SystemExit(f"Incomplete download for {name} at {start}")


def provision(name: str, size: int, expected: str) -> None:
    target = DIRECTORY / name
    partial = target.with_suffix(".gguf.partial")
    if target.is_symlink() or partial.is_symlink():
        raise ValueError("Unexpected symlink in model directory")
    if target.is_file():
        verify(target, size, expected)
        return
    with partial.open("ab") as stream, ThreadPoolExecutor(max_workers=4) as pool:
        for offset in range(stream.tell(), size, CHUNK * 4):
            print(f"Downloading {name} at {offset}/{size}", flush=True)
            parts = [pool.submit(part, name, size, i) for i in range(offset, min(size, offset + CHUNK * 4), CHUNK)]
            for future in parts:
                stream.write(future.result())
    verify(partial, size, expected)
    if target.exists():
        verify(target, size, expected)
        return
    os.replace(partial, target)


if __name__ == "__main__":
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for filename, (length, digest) in ARTIFACTS.items():
        provision(filename, length, digest)
        print(f"Verified {filename}", flush=True)
