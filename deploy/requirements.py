"""Emit Linux service dependencies from the same version pins as the local install."""
from pathlib import Path
import sys
import tomllib


def requirements(runtime: str, device: str = "cpu") -> list[str]:
    if runtime not in {"onnxruntime", "paddle"}:
        raise ValueError("Pilih onnxruntime atau paddle")
    if device not in {"cpu", "gpu"} or (device == "gpu" and runtime != "onnxruntime"):
        raise ValueError("Image GPU memerlukan ONNX Runtime.")
    deps = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    # Postgres runs separately. The native ONNX path does not import Paddle.
    # PyMuPDF 2.2 pulls in the CPU-only onnxruntime wheel and overwrites CUDA files.
    # Use the standalone PDF reader tested in the local environment.
    exclude = ("pgserver", "pymupdf") if runtime == "paddle" else ("pgserver", "pymupdf", "paddle")
    result = [dep for dep in deps if not dep.startswith(exclude)]
    result.extend(["pymupdf==1.28.2", "pyclipper==1.4.0", "PyYAML==6.0.2"])
    if device == "gpu":
        # The CUDA wheel provides CPUExecutionProvider as well. Never add the CPU wheel here.
        result.append("onnxruntime-gpu[cuda,cudnn]==1.22.0")
    elif runtime == "onnxruntime":
        result.append("onnxruntime==1.22.1")
    return result


def check_runtime(runtime: str, device: str) -> None:
    from importlib.metadata import distributions

    installed = {d.name.lower().replace("_", "-") for d in distributions()}
    wheels = installed & {"onnxruntime", "onnxruntime-gpu"}
    expected = "onnxruntime-gpu" if device == "gpu" else "onnxruntime"
    if len(wheels) > 1 or (runtime == "onnxruntime" and wheels != {expected}):
        raise RuntimeError(f"Runtime ONNX tidak sesuai dengan image {device}.")


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        check_runtime(*sys.argv[2:])
    else:
        print(*requirements(*sys.argv[1:]), sep="\n")
