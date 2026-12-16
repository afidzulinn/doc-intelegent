"""Emit Linux service dependencies from the same version pins as the local install."""
from pathlib import Path
import sys
import tomllib


def requirements(runtime: str) -> list[str]:
    if runtime not in {"onnxruntime", "paddle"}:
        raise ValueError("Pilih onnxruntime atau paddle")
    deps = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    # Postgres runs separately. The native ONNX path does not import Paddle.
    exclude = ("pgserver",) if runtime == "paddle" else ("pgserver", "paddle")
    result = [dep for dep in deps if not dep.startswith(exclude)]
    result.extend(["pyclipper==1.4.0", "PyYAML==6.0.2"])
    if runtime == "onnxruntime":
        result.append("onnxruntime==1.22.1")
    return result


if __name__ == "__main__":
    print(*requirements(sys.argv[1]), sep="\n")
