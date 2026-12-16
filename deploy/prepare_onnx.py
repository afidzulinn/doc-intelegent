"""One-time online provisioning. The app image never invokes this downloader."""
from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.request import urlopen

# Official repository revision, SHA-256 of inference.onnx, SHA-256 of inference.yml.
MODELS = {
    "PP-OCRv5_mobile_det": [
        "e6f4fa85f00e168c862bc462aebca69eef9b3d3d",
        "a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d",
        "98069072e1b6b37d727fd9d9f11725faa46d6ea0de012f2ed26caea011c37699"
    ],
    "latin_PP-OCRv5_mobile_rec": [
        "89d3a50e2c27e2e7cceeab0e944c25c807d5db4f",
        "7888113072263cb471b93f66dd5e2ad70548dc526fa1ace760d0d973dd121498",
        "0bbe984570f597af3638e50bdf2e8276f3ab26a61966096538b3b0d1849f5c84"
    ],
    "PP-LCNet_x1_0_textline_ori": [
        "7fdcf3cf7061163eda7183b224aa334bd33068f7",
        "38aa97cd4be591e0ad304e659f07ba30d946f27a63315433f6659c69c8778345",
        "8d5120d0e1a30a9df7ed46aa9119da3796ed066777089d1c1d705f132d5e90f9"
    ]
}
ROOT = Path(__file__).resolve().parents[1] / "models" / "paddleocr" / "official_models"


def provision(folder: Path = ROOT) -> None:
    for model, (revision, weights, config) in MODELS.items():
        target = folder / model
        target.mkdir(parents=True, exist_ok=True)
        for filename, expected in (("inference.onnx", weights), ("inference.yml", config)):
            path = target / filename
            if path.exists():
                if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    raise SystemExit(f"Versi lokal berbeda, berkas dipertahankan. Periksa {model}/{filename}")
                continue
            url = f"https://huggingface.co/PaddlePaddle/{model}_onnx/resolve/{revision}/{filename}"
            with urlopen(url, timeout=120) as response:
                data = response.read(16 * 1024 * 1024)
            if hashlib.sha256(data).hexdigest() != expected:
                raise SystemExit(f"SHA-256 tidak cocok untuk {model}/{filename}")
            with path.open("xb") as out:
                out.write(data)
        print(f"{model} OK", flush=True)


if __name__ == "__main__":
    provision()
