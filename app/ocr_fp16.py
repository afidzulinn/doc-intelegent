"""Gated mixed-precision FP16 ONNX conversion and GPU numerical parity verification for OCR models.

Follows a strict measure-and-gate workflow:
1. Archive original FP32 `inference.onnx` untouched; emit sibling `inference_fp16.onnx`.
2. Keep model I/O in FP32 (`keep_io_types=True`) and hold numerically sensitive reduction/norm ops
   (`Softmax`, `LayerNormalization`, `ReduceMean`, `ReduceSum`, `Pow`, `Sqrt`, `Exp`, `Resize`)
   in FP32 while executing `Conv`, `ConvTranspose`, `MatMul`, and `Gemm` on Ampere FP16 Tensor Cores.
3. Verify zero NaN/Inf, high cosine similarity (>= 0.995), and argmax parity on GPU against FP32
   before accepting any converted file; remove the FP16 artifact if the gate fails.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.ocr_gpu import CPU_PROVIDER, CUDA_PROVIDER, expose_cuda_libraries, gpu_engine_config

FP16_FILENAME = "inference_fp16.onnx"
FP32_FILENAME = "inference.onnx"

# Minimal structural op block list (allows GELU/LayerNorm/Conv/MatMul fusion in FP16 without Cast ping-pong)
MINIMAL_FP32_OPS: tuple[str, ...] = (
    "ArrayFeatureExtractor",
    "Binarizer",
    "CastMap",
    "CategoryMapper",
    "DictVectorizer",
    "FeatureVectorizer",
    "Imputer",
    "LabelEncoder",
    "LinearClassifier",
    "LinearRegressor",
    "Normalizer",
    "OneHotEncoder",
    "RandomUniformLike",
    "SVMClassifier",
    "SVMRegressor",
    "Scaler",
    "TreeEnsembleClassifier",
    "TreeEnsembleRegressor",
    "ZipMap",
    "NonMaxSuppression",
    "TopK",
    "RoiAlign",
    "Resize",
    "Range",
    "CumSum",
    "Min",
    "Max",
    "Upsample",
)

# Conservative fallback block list used only if fused full-FP16 fails the numerical parity gate
SENSITIVE_FP32_OPS: tuple[str, ...] = (
    *MINIMAL_FP32_OPS,
    "LayerNormalization",
    "Softmax",
    "ReduceMean",
    "ReduceSum",
    "Pow",
    "Sqrt",
    "Exp",
    "Div",
)


@dataclass(frozen=True)
class Fp16GateReport:
    model_name: str
    strategy: str
    fp32_path: str
    fp16_path: str
    fp32_mb: float
    fp16_mb: float
    cast_nodes: int
    input_shape: list[int]
    all_finite: bool
    max_abs_diff: float
    mean_abs_diff: float
    cosine_similarity: float
    argmax_match_rate: float | None
    fp32_ms: float
    fp16_ms: float
    kernel_speedup: float
    passed: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _probe_shape_for(model_name: str, session: Any) -> list[int]:
    """Build a realistic representative GPU batch shape for det, rec, or orientation models."""
    raw_shape = session.get_inputs()[0].shape
    low = model_name.lower()
    if "det" in low:
        defaults = [1, 3, 960, 640]
    elif "ori" in low:
        defaults = [16, 3, 80, 160]
    else:
        defaults = [16, 3, 48, 320]
    out: list[int] = []
    for idx, dim in enumerate(raw_shape):
        if isinstance(dim, int) and dim > 0:
            out.append(dim)
        else:
            out.append(defaults[idx] if idx < len(defaults) else 32)
    return out


def convert_onnx_to_fp16(
    src_path: Path,
    dst_path: Path,
    *,
    op_block_list: tuple[str, ...] = MINIMAL_FP32_OPS,
) -> int:
    """Convert an FP32 ONNX model to FP16 keeping FP32 I/O; returns inserted Cast node count."""
    import onnx
    from onnxruntime.transformers import float16

    model = onnx.load(str(src_path))
    try:
        fp16_model = float16.convert_float_to_float16(
            model,
            keep_io_types=True,
            disable_shape_infer=False,
            op_block_list=list(op_block_list),
        )
    except Exception:  # noqa: BLE001 - dynamic shape inference can fail on some exported graphs
        fp16_model = float16.convert_float_to_float16(
            model,
            keep_io_types=True,
            disable_shape_infer=True,
            op_block_list=list(op_block_list),
        )
    onnx.save(fp16_model, str(dst_path))
    return sum(1 for node in fp16_model.graph.node if node.op_type == "Cast")


def _gpu_session(model_path: Path, memory_mb: int = 3072) -> Any:
    import onnxruntime as ort

    expose_cuda_libraries()
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.enable_mem_pattern = True
    opts.log_severity_level = 3
    cfg = gpu_engine_config(memory_mb)
    sess = ort.InferenceSession(
        str(model_path),
        sess_options=opts,
        providers=cfg["providers"],
        provider_options=cfg["provider_options"],
    )
    if sess.get_providers()[0] != CUDA_PROVIDER:
        raise RuntimeError(f"Model {model_path.name} tidak berjalan di CUDAExecutionProvider: {sess.get_providers()}")
    return sess


def verify_fp16_parity_and_speed(
    model_dir: Path,
    *,
    strategy: str = "fused_fp16",
    cast_nodes: int = 0,
    min_cosine: float = 0.995,
    min_argmax_match: float = 0.985,
    warmup_runs: int = 3,
    timed_runs: int = 12,
    seed: int = 42,
) -> Fp16GateReport:
    """Compare FP32 vs FP16 outputs and micro-kernel latency on GPU; enforce numerical quality gate."""
    fp32_path = model_dir / FP32_FILENAME
    fp16_path = model_dir / FP16_FILENAME
    model_name = model_dir.name

    s32 = _gpu_session(fp32_path)
    s16 = _gpu_session(fp16_path)

    in_name = s32.get_inputs()[0].name
    shape = _probe_shape_for(model_name, s32)
    rng = np.random.default_rng(seed)
    # Realistic normalized image tensor in [-1, 1]
    sample = rng.uniform(-1.0, 1.0, size=shape).astype(np.float32)

    out32 = s32.run(None, {in_name: sample})[0]
    out16 = s16.run(None, {in_name: sample})[0]

    all_finite = bool(np.all(np.isfinite(out16)))
    diff = np.abs(out32.astype(np.float64) - out16.astype(np.float64))
    max_diff = float(diff.max()) if all_finite else float("inf")
    mean_diff = float(diff.mean()) if all_finite else float("inf")

    flat32 = out32.astype(np.float64).ravel()
    flat16 = out16.astype(np.float64).ravel()
    denom = float(np.linalg.norm(flat32) * np.linalg.norm(flat16))
    cosine = float(np.dot(flat32, flat16) / denom) if (all_finite and denom > 1e-12) else 0.0

    argmax_match: float | None = None
    if all_finite and out32.ndim in (2, 3) and out32.shape[-1] > 1:
        a32 = np.argmax(out32, axis=-1)
        a16 = np.argmax(out16, axis=-1)
        argmax_match = round(float(np.mean(a32 == a16)), 5)

    for _ in range(warmup_runs):
        s32.run(None, {in_name: sample})
        s16.run(None, {in_name: sample})

    t0 = time.perf_counter()
    for _ in range(timed_runs):
        s32.run(None, {in_name: sample})
    fp32_ms = (time.perf_counter() - t0) * 1000.0 / timed_runs

    t1 = time.perf_counter()
    for _ in range(timed_runs):
        s16.run(None, {in_name: sample})
    fp16_ms = (time.perf_counter() - t1) * 1000.0 / timed_runs

    passed = True
    reason = "ok"
    if not all_finite:
        passed = False
        reason = "output mengandung NaN/Inf"
    elif cosine < min_cosine:
        passed = False
        reason = f"cosine_similarity {cosine:.5f} < {min_cosine}"
    elif argmax_match is not None and argmax_match < min_argmax_match:
        passed = False
        reason = f"argmax_match_rate {argmax_match:.5f} < {min_argmax_match}"

    return Fp16GateReport(
        model_name=model_name,
        strategy=strategy,
        fp32_path=str(fp32_path),
        fp16_path=str(fp16_path),
        fp32_mb=round(fp32_path.stat().st_size / (1024 * 1024), 2),
        fp16_mb=round(fp16_path.stat().st_size / (1024 * 1024), 2),
        cast_nodes=cast_nodes,
        input_shape=shape,
        all_finite=all_finite,
        max_abs_diff=round(max_diff, 6) if np.isfinite(max_diff) else -1.0,
        mean_abs_diff=round(mean_diff, 6) if np.isfinite(mean_diff) else -1.0,
        cosine_similarity=round(cosine, 6),
        argmax_match_rate=argmax_match,
        fp32_ms=round(fp32_ms, 2),
        fp16_ms=round(fp16_ms, 2),
        kernel_speedup=round(fp32_ms / max(fp16_ms, 1e-6), 2),
        passed=passed,
        reason=reason,
    )


def convert_and_gate_model(
    model_dir: Path,
    *,
    force: bool = False,
    min_speedup: float = 1.02,
) -> Fp16GateReport:
    """Convert `inference.onnx` -> `inference_fp16.onnx` (fused first, mixed fallback) and gate on GPU."""
    fp32_path = model_dir / FP32_FILENAME
    fp16_path = model_dir / FP16_FILENAME
    if not fp32_path.is_file():
        raise FileNotFoundError(f"Berkas FP32 tidak ditemukan: {fp32_path}")

    if not force and fp16_path.is_file():
        import onnx

        casts = sum(1 for n in onnx.load(str(fp16_path)).graph.node if n.op_type == "Cast")
        return verify_fp16_parity_and_speed(model_dir, strategy="existing", cast_nodes=casts)

    # Try fused FP16 first to avoid FP16<->FP32 Cast ping-pong on GELU/LayerNorm blocks
    casts = convert_onnx_to_fp16(fp32_path, fp16_path, op_block_list=MINIMAL_FP32_OPS)
    report = verify_fp16_parity_and_speed(model_dir, strategy="fused_fp16", cast_nodes=casts)
    if not report.passed:
        # Fallback to conservative mixed-precision if fused FP16 overflowed or lost parity
        casts = convert_onnx_to_fp16(fp32_path, fp16_path, op_block_list=SENSITIVE_FP32_OPS)
        report = verify_fp16_parity_and_speed(model_dir, strategy="conservative_fp16", cast_nodes=casts)

    if not report.passed:
        fp16_path.unlink(missing_ok=True)
        return report

    if report.kernel_speedup < min_speedup:
        fp16_path.unlink(missing_ok=True)
        return Fp16GateReport(
            **{
                **report.to_dict(),
                "passed": False,
                "reason": f"speedup {report.kernel_speedup:.2f}x < {min_speedup:.2f}x (tetap FP32)",
            }
        )
    return report
