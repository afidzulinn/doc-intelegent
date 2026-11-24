"""Offline-first model & runtime preparation script for Document Intelligence MVP.

Run this script ONCE while online before starting the airgapped API and workers:
    .venv\\Scripts\\python.exe scripts\\prepare_models.py

All artifacts are stored inside `<repo>/models/` and `<repo>/bin/` so runtime
services can execute with zero outbound network access (`OFFLINE_MODE=1`).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = REPO_ROOT / "models"
BIN_DIR = REPO_ROOT / "bin" / "llama-cpp"


def ensure_dirs() -> None:
    for sub in ("multilingual-e5-small", "llm", "paddleocr", "hf_cache", "docling"):
        (MODELS_DIR / sub).mkdir(parents=True, exist_ok=True)
    BIN_DIR.mkdir(parents=True, exist_ok=True)


def prepare_embedding_model() -> None:
    target = MODELS_DIR / "multilingual-e5-small"
    if (target / "config.json").exists() and any(
        path.is_file() for path in (target / "model.safetensors", target / "pytorch_model.bin")
    ):
        print(f"[ok] Embedding model already present at {target}")
        return
    print("[..] Downloading intfloat/multilingual-e5-small ...")
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id="intfloat/multilingual-e5-small",
        revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
        local_dir=str(target),
        ignore_patterns=["onnx/*", "openvino/*", "pytorch_model.bin", "*.ot", "*.msgpack", "tf_model.h5"],
    )
    print(f"[ok] Saved intfloat/multilingual-e5-small -> {target}")


def prepare_gguf_models(include_4b: bool = True) -> None:
    from huggingface_hub import hf_hub_download

    specs = [
        ("ggml-org/Qwen3-1.7B-GGUF", "Qwen3-1.7B-Q4_K_M.gguf", "daeb8e2d528a760970442092f6bf1e55c3b659eb"),
    ]
    if include_4b:
        specs.append(("Qwen/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf", "bc640142c66e1fdd12af0bd68f40445458f3869b"))

    llm_dir = MODELS_DIR / "llm"
    for repo_id, filename, revision in specs:
        dest = llm_dir / filename
        if dest.exists() and dest.stat().st_size > 100_000_000:
            print(f"[ok] GGUF already present: {dest.name} ({dest.stat().st_size / 1e9:.2f} GB)")
            continue
        print(f"[..] Downloading {repo_id}/{filename} ...")
        hf_hub_download(
            repo_id=repo_id,
            filename=filename,
            revision=revision,
            local_dir=str(llm_dir),
        )
        print(f"[ok] Saved {dest.name} ({dest.stat().st_size / 1e9:.2f} GB)")


def _download_url(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "docintel-setup/1.0"})
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as fh:
        shutil.copyfileobj(resp, fh)


def prepare_llama_cpp() -> None:
    server_exe = BIN_DIR / "llama-server.exe"
    if server_exe.exists():
        print(f"[ok] llama-server.exe already present at {server_exe}")
        return

    print("[..] Fetching ggml-org/llama.cpp Windows release metadata ...")
    req = urllib.request.Request(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10",
        headers={"User-Agent": "docintel-setup/1.0", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    chosen = None
    chosen_tag = "unknown"
    cudart_asset = None
    for release in releases:
        assets = {a["name"]: a["browser_download_url"] for a in release.get("assets", [])}
        cuda_12 = next(
            (
                (name, url)
                for name, url in assets.items()
                if "bin-win-cuda-12" in name and name.endswith("-x64.zip") and not name.startswith("cudart-")
            ),
            None,
        )
        cuda_any = next(
            (
                (name, url)
                for name, url in assets.items()
                if "bin-win-cuda-" in name and name.endswith("-x64.zip") and not name.startswith("cudart-")
            ),
            None,
        )
        cpu_zip = next(
            ((name, url) for name, url in assets.items() if "bin-win-cpu-x64.zip" in name),
            None,
        )
        pick = cuda_12 or cpu_zip or cuda_any
        if pick is not None:
            chosen = pick
            chosen_tag = release.get("tag_name", "unknown")
            if pick == cuda_12 or pick == cuda_any:
                cudart_asset = next(
                    ((n, u) for n, u in assets.items() if n.startswith("cudart-llama-bin-win-cuda-") and n.endswith("-x64.zip")),
                    None,
                )
            break

    if not chosen:
        raise RuntimeError("Could not find Windows x64 llama.cpp zip in recent releases")

    name, url = chosen
    zip_path = BIN_DIR / name
    print(f"[..] Downloading {name} ({chosen_tag}) ...")
    _download_url(url, zip_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            target_file = BIN_DIR / Path(member.filename).name
            with zf.open(member) as src, open(target_file, "wb") as dst:
                shutil.copyfileobj(src, dst)
    zip_path.unlink(missing_ok=True)

    if cudart_asset is not None:
        cname, curl = cudart_asset
        czip = BIN_DIR / cname
        print(f"[..] Downloading {cname} ...")
        _download_url(curl, czip)
        with zipfile.ZipFile(czip, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target_file = BIN_DIR / Path(member.filename).name
                if not target_file.exists():
                    with zf.open(member) as src, open(target_file, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        czip.unlink(missing_ok=True)

    # Also copy local CUDA 12.4 runtime DLLs beside llama-server.exe if installed on host
    cuda_bin = Path("C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.4/bin")
    if cuda_bin.exists():
        for dll_pattern in ("cudart64_*.dll", "cublas64_*.dll", "cublasLt64_*.dll"):
            for dll in cuda_bin.glob(dll_pattern):
                dest_dll = BIN_DIR / dll.name
                if not dest_dll.exists():
                    shutil.copy2(dll, dest_dll)

    print(f"[ok] Installed llama-server.exe ({chosen_tag}) -> {BIN_DIR}")


def prepare_paddleocr() -> None:
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(MODELS_DIR / "paddleocr")
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    try:
        import numpy as np
        from paddleocr import PaddleOCR
    except ImportError:
        print("[skip] paddleocr not installed yet; skipping PP-OCRv5 mobile warm-up")
        return

    print("[..] Warming up PaddleOCR PP-OCRv5_mobile_det + latin_PP-OCRv5_mobile_rec ...")
    ocr = PaddleOCR(
        text_detection_model_name="PP-OCRv5_mobile_det",
        text_recognition_model_name="latin_PP-OCRv5_mobile_rec",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=True,
        device="cpu",
        cpu_threads=4,
        enable_mkldnn=False,
    )
    dummy = np.full((120, 400, 3), 255, dtype=np.uint8)
    _ = ocr.predict(dummy)
    print(f"[ok] Cached PP-OCRv5 mobile weights in {MODELS_DIR / 'paddleocr'}")


def prepare_docling() -> None:
    from huggingface_hub import snapshot_download

    models = (
        ("ds4sd/docling-layout-heron", "8f39ad3", ["*.json", "model.safetensors", "README.md"]),
        ("ds4sd/docling-models", "v2.3.0", ["model_artifacts/tableformer/accurate/*", "README.md"]),
    )
    for repo_id, revision, patterns in models:
        target = MODELS_DIR / "docling" / repo_id.replace("/", "--")
        snapshot_download(repo_id, revision=revision, local_dir=target, allow_patterns=patterns)
        print(f"[ok] Saved {repo_id} ({revision}) -> {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare local models and binaries.")
    parser.add_argument("--skip-4b", action="store_true", help="Skip downloading Qwen3-4B GGUF")
    parser.add_argument("--only", choices=["embeddings", "llm", "llama-cpp", "ocr", "docling"], default=None)
    args = parser.parse_args()

    ensure_dirs()
    if args.only in (None, "embeddings"):
        prepare_embedding_model()
    if args.only in (None, "llama-cpp"):
        prepare_llama_cpp()
    if args.only in (None, "llm"):
        prepare_gguf_models(include_4b=not args.skip_4b)
    if args.only in (None, "ocr"):
        prepare_paddleocr()
    if args.only == "docling":
        prepare_docling()


if __name__ == "__main__":
    main()
