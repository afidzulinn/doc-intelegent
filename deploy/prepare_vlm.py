"""Download the optional PaddleOCR-VL model in the isolated setup service only."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

REVISION = "511b09642bb324401f15f97cc23bc67e8f0a291d"
SOURCE = f"https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6-GGUF/resolve/{REVISION}/"
ARTIFACTS = {
    "PaddleOCR-VL-1.6-GGUF.gguf": (935769056, "f3ae46ec885050acf4b3d31944431e1fd90d50664fb09126af4a3c050ba14ee8"),
    "PaddleOCR-VL-1.6-GGUF-mmproj.gguf": (881770560, "204d757d7610d9b3faab10d506d69e5b244e32bf765e2bab2d0167e65e0a058a"),
}


def provision(target: Path, size: int, digest: str) -> None:
    partial = target.with_suffix(".gguf.partial")
    if target.is_symlink() or partial.is_symlink():
        raise ValueError("Unexpected symlink in model directory")
    path = target if target.exists() else partial
    if path == partial:
        print(f"Menyiapkan {target.name}", flush=True)
        with urlopen(SOURCE + target.name, timeout=120) as response, partial.open("wb") as stream:
            while block := response.read(1024 * 1024):
                if stream.tell() + len(block) > size:
                    raise ValueError(f"Ukuran unduhan tidak sesuai untuk {target.name}")
                stream.write(block)
    with path.open("rb") as stream:
        if path.stat().st_size != size or hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Integritas {path.name} tidak cocok. Periksa berkas sebelum melanjutkan.")
    if path == partial:
        partial.replace(target)
    print(f"SHA-256 OK · {target.name}", flush=True)


if __name__ == "__main__":
    directory = Path(__file__).resolve().parents[1] / "models" / "vlm" / "PaddleOCR-VL-1.6"
    directory.mkdir(parents=True, exist_ok=True)
    for name, (length, checksum) in ARTIFACTS.items():
        provision(directory / name, length, checksum)
