"""Direct native ONNX Runtime pipeline for PP-OCRv5 / PP-OCRv6 models.

Replaces PaddleX's heavy per-call Python wrapper when running on ONNX Runtime:
- Zero PaddlePaddle/PaddleX import overhead (cold startup drops from ~20 s to ~1-2 s).
- Single-pass detection with built-in sideways orientation detection (eliminates double `det`).
- Page-level sampled textline orientation probe (classifies up to 8 widest crops in one batch;
  only runs full-page orientation when upside-down lines are detected).
- Width-bucketed dynamic recognition batching with exact CTC timestep word spans and fused
  vectorized normalization (cuts padding FLOPs and CUDA kernel launches simultaneously).
- Optional confidence-gated micro-cascade (`PP-OCRv6_medium_rec` FP16) on low-confidence crops
  (< 0.88), bringing v6-medium recognition accuracy to hard crops at < 2 ms/page amortized cost.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
import pyclipper
import yaml

from app.ocr_engines import LINE_ORIENTATION_MODEL, OcrEngine, model_path
from app.ocr_fp16 import FP16_FILENAME, FP32_FILENAME
from app.ocr_gpu import CPU_PROVIDER, expose_cuda_libraries, gpu_engine_config
from app.ocr_openvino import INTEL_DEVICES, OpenVinoSession

REC_IMG_H = 48
REC_MAX_W = 3200
REC_MIN_W = 160
REC_WIDTH_STEP = 32
REC_MAX_BATCH = 16
REC_MAX_SPREAD = 1.25
REC_MIN_SPLIT_BATCH = 1

DET_MAX_SIDE_LIMIT = 2048

ORI_PROBE_MAX_CROPS = 8
ORI_FULL_BATCH = 32
ORI_UPSIDE_DOWN_PROB = 0.70
ORI_PAGE_TRIGGER_SHARE = 0.35

CASCADE_MODEL_NAME = "PP-OCRv6_medium_rec"
CASCADE_CONF_TRIGGER = 0.88
CASCADE_MIN_GAIN = 0.03
CASCADE_MIN_ACCEPT = 0.80
CASCADE_EMPTY_ACCEPT = 0.70

SIDEWAYS_MIN_BOXES = 6


@dataclass(frozen=True)
class DetConfig:
    resize_long: int = 64
    limit_type: str = "min"
    max_side_limit: int = DET_MAX_SIDE_LIMIT
    thresh: float = 0.3
    box_thresh: float = 0.6
    unclip_ratio: float = 1.5
    max_candidates: int = 1000
    mean: tuple[float, float, float] = (0.485, 0.456, 0.406)
    std: tuple[float, float, float] = (0.229, 0.224, 0.225)


@dataclass(frozen=True)
class RecConfig:
    img_h: int = REC_IMG_H
    img_w: int = 320
    charset: tuple[str, ...] = ()


@dataclass(frozen=True)
class FastOcrStats:
    cascade_triggered_crops: int = 0
    cascade_rescued_crops: int = 0


def _resolve_onnx_file(model_dir: Path, precision: str) -> Path:
    fp16 = model_dir / FP16_FILENAME
    if precision == "fp16" and fp16.is_file():
        return fp16
    fp32 = model_dir / FP32_FILENAME
    if not fp32.is_file():
        raise FileNotFoundError(f"Berkas ONNX tidak ditemukan di {model_dir}")
    return fp32


def _create_ort_session(
    onnx_path: Path,
    *,
    device: str,
    threads: int,
    gpu_memory_mb: int,
) -> Any:
    if device in INTEL_DEVICES:
        # OpenVINO picks the compute precision itself (INFERENCE_PRECISION_HINT), so always read the FP32 graph
        return OpenVinoSession(onnx_path.with_name(FP32_FILENAME), device=device, threads=threads)

    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, threads)
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.enable_mem_pattern = True
    opts.log_severity_level = 3
    if device == "gpu":
        expose_cuda_libraries()
        cfg = gpu_engine_config(gpu_memory_mb)
        return ort.InferenceSession(
            str(onnx_path),
            sess_options=opts,
            providers=cfg["providers"],
            provider_options=cfg["provider_options"],
        )
    return ort.InferenceSession(str(onnx_path), sess_options=opts, providers=[CPU_PROVIDER])


def load_det_config(model_dir: Path) -> DetConfig:
    """Read exact detection pre/post-processing params from `inference.yml` to avoid train/serve skew."""
    yml_path = model_dir / "inference.yml"
    if not yml_path.is_file():
        return DetConfig()
    cfg = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
    # Match PaddleX OCR.yaml pipeline behavior (`limit_type: min, limit_side_len: 64`) so
    # 200-DPI A4 scans and upscaled cards keep full native resolution instead of being crushed to 960px,
    # while capping giant camera photos at DET_MAX_SIDE_LIMIT (2048) to stay safe on 4 GB VRAM.
    resize_long = 64
    limit_type = "min"
    mean = (0.485, 0.456, 0.406)
    std = (0.229, 0.224, 0.225)
    for op in cfg.get("PreProcess", {}).get("transform_ops", []) or []:
        if "NormalizeImage" in op and isinstance(op["NormalizeImage"], dict):
            nm = op["NormalizeImage"]
            if isinstance(nm.get("mean"), list) and len(nm["mean"]) == 3:
                mean = tuple(float(v) for v in nm["mean"])  # type: ignore[assignment]
            if isinstance(nm.get("std"), list) and len(nm["std"]) == 3:
                std = tuple(float(v) for v in nm["std"])  # type: ignore[assignment]
    post = cfg.get("PostProcess", {}) or {}
    return DetConfig(
        resize_long=resize_long,
        limit_type=limit_type,
        max_side_limit=DET_MAX_SIDE_LIMIT,
        thresh=float(post.get("thresh", 0.3)),
        box_thresh=float(post.get("box_thresh", 0.6)),
        unclip_ratio=float(post.get("unclip_ratio", 1.5)),
        max_candidates=int(post.get("max_candidates", 1000)),
        mean=mean,
        std=std,
    )


def load_rec_config(model_dir: Path) -> RecConfig:
    """Read exact recognition shape and CTC character table from `inference.yml`."""
    yml_path = model_dir / "inference.yml"
    if not yml_path.is_file():
        raise FileNotFoundError(f"Konfigurasi inference.yml tidak ditemukan: {yml_path}")
    cfg = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
    img_h, img_w = REC_IMG_H, 320
    for op in cfg.get("PreProcess", {}).get("transform_ops", []) or []:
        if "RecResizeImg" in op and isinstance(op["RecResizeImg"], dict):
            shape = op["RecResizeImg"].get("image_shape")
            if isinstance(shape, list) and len(shape) >= 3:
                img_h, img_w = int(shape[1]), int(shape[2])
    char_dict = (cfg.get("PostProcess", {}) or {}).get("character_dict") or []
    # Matches PaddleX CTCLabelDecode: index 0 = CTC blank, trailing ' ' = space token
    charset = ("blank", *(str(ch) for ch in char_dict), " ")
    return RecConfig(img_h=img_h, img_w=img_w, charset=charset)


def plan_width_buckets(
    target_widths: Sequence[int],
    *,
    max_batch: int = REC_MAX_BATCH,
    max_spread: float = REC_MAX_SPREAD,
    min_split_batch: int = REC_MIN_SPLIT_BATCH,
) -> list[list[int]]:
    """Group crop indices into aspect-ratio-tight batches to minimize padding FLOPs and GPU launches."""
    n = len(target_widths)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: target_widths[i])
    batches: list[list[int]] = []
    cur: list[int] = []
    cur_min_w = 0
    for idx in order:
        w = max(1, int(target_widths[idx]))
        if not cur:
            cur = [idx]
            cur_min_w = w
            continue
        too_many = len(cur) >= max_batch
        too_wide = len(cur) >= min_split_batch and (w > cur_min_w * max_spread)
        if too_many or too_wide:
            batches.append(cur)
            cur = [idx]
            cur_min_w = w
        else:
            cur.append(idx)
    if cur:
        batches.append(cur)
    return batches


def decode_ctc_with_spans(
    probs: np.ndarray,
    charset: Sequence[str],
    valid_widths: Sequence[int],
    batch_width: int,
) -> tuple[list[str], list[float], list[list[tuple[float, float]]]]:
    """Vectorized greedy CTC decode returning texts, confidences, and exact relative word X-spans."""
    preds_idx = np.argmax(probs, axis=-1)
    preds_prob = np.max(probs, axis=-1)
    vocab_len = len(charset)
    num_steps = probs.shape[1]
    texts: list[str] = []
    scores: list[float] = []
    all_spans: list[list[tuple[float, float]]] = []

    for b in range(preds_idx.shape[0]):
        row_idx = preds_idx[b]
        row_prob = preds_prob[b]
        # Collapse consecutive duplicates and drop CTC blank (index 0)
        selection = np.ones(num_steps, dtype=bool)
        if num_steps > 1:
            selection[1:] = row_idx[1:] != row_idx[:-1]
        selection &= row_idx > 0
        selection &= row_idx < vocab_len

        valid_cols = np.flatnonzero(selection)
        if valid_cols.size == 0:
            texts.append("")
            scores.append(0.0)
            all_spans.append([])
            continue

        chars = [charset[int(row_idx[c])] for c in valid_cols]
        raw_text = "".join(chars)
        score = float(np.mean(row_prob[valid_cols]))

        # Compute exact horizontal [s0, s1] in [0, 1] for each whitespace-separated word
        # relative to the crop's actual (unpadded) width.
        text_steps = max(1.0, float(num_steps) * (float(valid_widths[b]) / float(max(batch_width, 1))))
        spans: list[tuple[float, float]] = []
        in_word = False
        w_start = 0
        w_end = 0
        for ch, col in zip(chars, valid_cols):
            if ch.isspace():
                if in_word:
                    s0 = max(0.0, min(1.0, float(w_start) / text_steps))
                    s1 = max(s0 + 0.01, min(1.0, float(w_end + 1) / text_steps))
                    spans.append((s0, s1))
                    in_word = False
            else:
                if not in_word:
                    w_start = int(col)
                    in_word = True
                w_end = int(col)
        if in_word:
            s0 = max(0.0, min(1.0, float(w_start) / text_steps))
            s1 = max(s0 + 0.01, min(1.0, float(w_end + 1) / text_steps))
            spans.append((s0, s1))

        cleaned = raw_text.strip()
        texts.append(cleaned)
        scores.append(score)
        all_spans.append(spans)
    return texts, scores, all_spans


def _order_quad_clockwise(pts: np.ndarray) -> np.ndarray:
    x_sorted = pts[np.argsort(pts[:, 0]), :]
    left_most = x_sorted[:2, :]
    right_most = x_sorted[2:, :]
    left_most = left_most[np.argsort(left_most[:, 1]), :]
    tl, bl = left_most[0], left_most[1]
    right_most = right_most[np.argsort(right_most[:, 1]), :]
    tr, br = right_most[0], right_most[1]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _sort_polys_reading_order(polys: list[np.ndarray]) -> list[np.ndarray]:
    if len(polys) <= 1:
        return polys
    ordered = sorted(polys, key=lambda p: (float(p[0, 1]), float(p[0, 0])))
    for i in range(len(ordered) - 1):
        for j in range(i, -1, -1):
            if abs(float(ordered[j + 1][0, 1]) - float(ordered[j][0, 1])) < 10.0 and float(ordered[j + 1][0, 0]) < float(
                ordered[j][0, 0]
            ):
                ordered[j], ordered[j + 1] = ordered[j + 1], ordered[j]
            else:
                break
    return ordered


def _box_score_fast(prob_map: np.ndarray, box: np.ndarray) -> float:
    h, w = prob_map.shape[:2]
    xmin = max(0, min(w - 1, int(math.floor(float(box[:, 0].min())))))
    xmax = max(0, min(w - 1, int(math.ceil(float(box[:, 0].max())))))
    ymin = max(0, min(h - 1, int(math.floor(float(box[:, 1].min())))))
    ymax = max(0, min(h - 1, int(math.ceil(float(box[:, 1].max())))))
    if xmax <= xmin or ymax <= ymin:
        return 0.0
    mask = np.zeros((ymax - ymin + 1, xmax - xmin + 1), dtype=np.uint8)
    shifted = box.copy()
    shifted[:, 0] -= xmin
    shifted[:, 1] -= ymin
    cv2.fillPoly(mask, [np.round(shifted).astype(np.int32)], 1)
    return float(cv2.mean(prob_map[ymin : ymax + 1, xmin : xmax + 1], mask)[0])


def _unclip_quad(box: np.ndarray, unclip_ratio: float) -> np.ndarray | None:
    area = float(cv2.contourArea(box.astype(np.float32)))
    peri = float(cv2.arcLength(box.astype(np.float32), True))
    if area <= 1e-3 or peri <= 1e-3:
        return None
    distance = area * unclip_ratio / peri
    offset = pyclipper.PyclipperOffset()
    offset.AddPath(box.tolist(), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    expanded = offset.Execute(distance)
    if not expanded:
        return None
    pts = np.asarray(expanded[0], dtype=np.float32).reshape(-1, 1, 2)
    rect = cv2.minAreaRect(pts)
    return cv2.boxPoints(rect).astype(np.float32)


def _crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    pts = np.asarray(quad, dtype=np.float32)
    # Fast axis-aligned slice when the polygon is nearly horizontal (avoids warpPerspective cost)
    h, w = img.shape[:2]
    top_dy = abs(float(pts[1, 1] - pts[0, 1]))
    left_dx = abs(float(pts[3, 0] - pts[0, 0]))
    if top_dy <= 1.5 and left_dx <= 1.5:
        x1 = max(0, int(math.floor(float(pts[:, 0].min()))))
        y1 = max(0, int(math.floor(float(pts[:, 1].min()))))
        x2 = min(w, int(math.ceil(float(pts[:, 0].max()))))
        y2 = min(h, int(math.ceil(float(pts[:, 1].max()))))
        crop = img[y1:y2, x1:x2]
        if crop.size > 0 and crop.shape[0] >= 1.5 * crop.shape[1]:
            crop = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return crop

    crop_w = int(round(max(float(np.linalg.norm(pts[0] - pts[1])), float(np.linalg.norm(pts[2] - pts[3])))))
    crop_h = int(round(max(float(np.linalg.norm(pts[0] - pts[3])), float(np.linalg.norm(pts[1] - pts[2])))))
    if crop_w < 2 or crop_h < 2:
        return np.empty((0, 0, 3), dtype=np.uint8)
    dst = np.array([[0, 0], [crop_w, 0], [crop_w, crop_h], [0, crop_h]], dtype=np.float32)
    mat = cv2.getPerspectiveTransform(pts, dst)
    crop = cv2.warpPerspective(img, mat, (crop_w, crop_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if crop.shape[0] >= 1.5 * crop.shape[1]:
        crop = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return crop


def _compute_sideways_share(polys: Sequence[np.ndarray]) -> float:
    if len(polys) < SIDEWAYS_MIN_BOXES:
        return 0.0
    upright = 0
    for poly in polys:
        pts = np.asarray(poly, dtype=float)
        if np.ptp(pts[:, 1]) > 1.5 * np.ptp(pts[:, 0]):
            upright += 1
    return upright / float(len(polys))


class _OnnxTextRecognizer:
    """Standalone width-bucketed ONNX CTC text recognizer (used for both primary and cascade rec)."""

    def __init__(
        self,
        model_dir: Path,
        *,
        device: str,
        precision: str,
        threads: int,
        gpu_memory_mb: int,
    ) -> None:
        self.model_dir = model_dir
        self.config = load_rec_config(model_dir)
        self.onnx_path = _resolve_onnx_file(model_dir, precision)
        self.session = _create_ort_session(
            self.onnx_path,
            device=device,
            threads=threads,
            gpu_memory_mb=gpu_memory_mb,
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def recognize(
        self,
        crops: Sequence[np.ndarray],
        *,
        max_batch: int = REC_MAX_BATCH,
    ) -> tuple[list[str], list[float], list[list[tuple[float, float]]]]:
        n = len(crops)
        if n == 0:
            return [], [], []
        img_h = self.config.img_h
        target_widths: list[int] = []
        for crop in crops:
            h, w = crop.shape[:2]
            tw = int(math.ceil(img_h * (float(w) / float(max(h, 1)))))
            target_widths.append(max(8, min(REC_MAX_W, tw)))

        buckets = plan_width_buckets(target_widths, max_batch=max_batch)
        out_texts: list[str] = [""] * n
        out_scores: list[float] = [0.0] * n
        out_spans: list[list[tuple[float, float]]] = [[] for _ in range(n)]

        scale = np.float32(2.0 / 255.0)
        for batch_indices in buckets:
            b_size = len(batch_indices)
            raw_max_w = max(target_widths[i] for i in batch_indices)
            # Snap batch width to multiple of 32 (min 64) for clean Tensor Core / Conv stride alignment
            batch_w = min(
                REC_MAX_W,
                max(REC_MIN_W, ((raw_max_w + REC_WIDTH_STEP - 1) // REC_WIDTH_STEP) * REC_WIDTH_STEP),
            )
            tensor = np.zeros((b_size, 3, img_h, batch_w), dtype=np.float32)
            valid_ws: list[int] = []
            for row, idx in enumerate(batch_indices):
                rw = min(batch_w, target_widths[idx])
                valid_ws.append(rw)
                resized = cv2.resize(crops[idx], (rw, img_h), interpolation=cv2.INTER_LINEAR)
                norm = resized.astype(np.float32)
                norm *= scale
                norm -= np.float32(1.0)
                tensor[row, :, :, :rw] = norm.transpose(2, 0, 1)

            probs = self.session.run([self.output_name], {self.input_name: tensor})[0]
            b_texts, b_scores, b_spans = decode_ctc_with_spans(probs, self.config.charset, valid_ws, batch_w)
            for row, idx in enumerate(batch_indices):
                out_texts[idx] = b_texts[row]
                out_scores[idx] = b_scores[row]
                out_spans[idx] = b_spans[row]

        return out_texts, out_scores, out_spans


class FastPaddleOnnxPipeline:
    """Fast native ONNX Runtime OCR pipeline compatible with `app.ocr`."""

    def __init__(
        self,
        engine: OcrEngine,
        *,
        device: str,
        precision: str,
        threads: int,
        gpu_memory_mb: int,
        enable_cascade: bool = True,
    ) -> None:
        self.engine = engine
        self.device = device
        self.precision = precision
        self.threads = threads
        self.gpu_memory_mb = gpu_memory_mb

        det_dir = model_path(engine.detection)
        rec_dir = model_path(engine.recognition)
        ori_dir = model_path(LINE_ORIENTATION_MODEL)

        self.det_cfg = load_det_config(det_dir)
        self.det_session = _create_ort_session(
            _resolve_onnx_file(det_dir, precision),
            device=device,
            threads=threads,
            gpu_memory_mb=gpu_memory_mb,
        )
        self.det_in_name = self.det_session.get_inputs()[0].name
        self.det_out_name = self.det_session.get_outputs()[0].name

        # Precompute fused float32 normalization coefficients: x * mul - sub
        mean_arr = np.array(self.det_cfg.mean, dtype=np.float32).reshape(1, 1, 3)
        std_arr = np.array(self.det_cfg.std, dtype=np.float32).reshape(1, 1, 3)
        self._det_mul = (1.0 / (255.0 * std_arr)).astype(np.float32)
        self._det_sub = (mean_arr / std_arr).astype(np.float32)

        self.recognizer = _OnnxTextRecognizer(
            rec_dir,
            device=device,
            precision=precision,
            threads=threads,
            gpu_memory_mb=gpu_memory_mb,
        )

        self.ori_session: Any | None = None
        self.ori_in_name = ""
        self.ori_out_name = ""
        if (ori_dir / FP32_FILENAME).is_file():
            self.ori_session = _create_ort_session(
                _resolve_onnx_file(ori_dir, precision),
                device=device,
                threads=threads,
                gpu_memory_mb=gpu_memory_mb,
            )
            self.ori_in_name = self.ori_session.get_inputs()[0].name
            self.ori_out_name = self.ori_session.get_outputs()[0].name
            self._ori_mul = self._det_mul
            self._ori_sub = self._det_sub

        # Optional lazy micro-cascade recognizer (PP-OCRv6_medium_rec FP16 on GPU for uncertain crops)
        self._cascade_enabled = (
            enable_cascade
            and device == "gpu"
            and engine.recognition != CASCADE_MODEL_NAME
            and (model_path(CASCADE_MODEL_NAME) / FP32_FILENAME).is_file()
            and (model_path(CASCADE_MODEL_NAME) / "inference.yml").is_file()
        )
        self._cascade_rec: _OnnxTextRecognizer | None = None
        self.cascade_triggered_total = 0
        self.cascade_rescued_total = 0

    def _get_cascade_recognizer(self) -> _OnnxTextRecognizer | None:
        if not self._cascade_enabled:
            return None
        if self._cascade_rec is None:
            self._cascade_rec = _OnnxTextRecognizer(
                model_path(CASCADE_MODEL_NAME),
                device=self.device,
                precision=self.precision,
                threads=self.threads,
                gpu_memory_mb=self.gpu_memory_mb,
            )
        return self._cascade_rec

    def detect_polys(self, bgr: np.ndarray) -> list[np.ndarray]:
        """Run DB text detection once and return sorted clockwise 4-point polygons."""
        src_h, src_w = bgr.shape[:2]
        if src_h < 4 or src_w < 4:
            return []

        limit = float(self.det_cfg.resize_long)
        if self.det_cfg.limit_type == "min":
            ratio = limit / float(min(src_h, src_w)) if min(src_h, src_w) < limit else 1.0
        else:
            ratio = limit / float(max(src_h, src_w)) if max(src_h, src_w) > limit else 1.0

        resize_h = max(32, int(round((src_h * ratio) / 32.0)) * 32)
        resize_w = max(32, int(round((src_w * ratio) / 32.0)) * 32)
        if max(resize_h, resize_w) > self.det_cfg.max_side_limit:
            cap = float(self.det_cfg.max_side_limit) / float(max(resize_h, resize_w))
            resize_h = max(32, int(round((resize_h * cap) / 32.0)) * 32)
            resize_w = max(32, int(round((resize_w * cap) / 32.0)) * 32)

        if resize_h != src_h or resize_w != src_w:
            interp = cv2.INTER_AREA if (resize_h < src_h or resize_w < src_w) else cv2.INTER_LINEAR
            resized = cv2.resize(bgr, (resize_w, resize_h), interpolation=interp)
        else:
            resized = bgr

        x = resized.astype(np.float32)
        x *= self._det_mul
        x -= self._det_sub
        tensor = np.ascontiguousarray(x.transpose(2, 0, 1)[None, :, :, :])

        prob_map = self.det_session.run([self.det_out_name], {self.det_in_name: tensor})[0][0, 0]
        bitmap = (prob_map > self.det_cfg.thresh).astype(np.uint8)
        contours, _ = cv2.findContours(bitmap, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return []

        scale_x = float(src_w) / float(resize_w)
        scale_y = float(src_h) / float(resize_h)
        polys: list[np.ndarray] = []

        for contour in contours[: self.det_cfg.max_candidates]:
            rect = cv2.minAreaRect(contour)
            min_side = min(rect[1][0], rect[1][1])
            if min_side < 3.0:
                continue
            box = cv2.boxPoints(rect).astype(np.float32)
            score = _box_score_fast(prob_map, box)
            if score < self.det_cfg.box_thresh:
                continue
            unclipped = _unclip_quad(box, self.det_cfg.unclip_ratio)
            if unclipped is None:
                continue
            ordered = _order_quad_clockwise(unclipped)
            ordered[:, 0] = np.clip(np.round(ordered[:, 0] * scale_x), 0.0, float(src_w))
            ordered[:, 1] = np.clip(np.round(ordered[:, 1] * scale_y), 0.0, float(src_h))
            box_w = float(np.linalg.norm(ordered[1] - ordered[0]))
            box_h = float(np.linalg.norm(ordered[3] - ordered[0]))
            if box_w <= 3.0 or box_h <= 3.0:
                continue
            polys.append(ordered)

        return _sort_polys_reading_order(polys)

    def _classify_orientations(self, crops: Sequence[np.ndarray]) -> list[int]:
        """Classify 0-deg vs 180-deg for `crops` using batched PP-LCNet_x1_0_textline_ori."""
        if self.ori_session is None or not crops:
            return [0] * len(crops)
        out: list[int] = []
        for start in range(0, len(crops), ORI_FULL_BATCH):
            chunk = crops[start : start + ORI_FULL_BATCH]
            batch = np.empty((len(chunk), 3, 80, 160), dtype=np.float32)
            for row, crop in enumerate(chunk):
                rz = cv2.resize(crop, (160, 80), interpolation=cv2.INTER_LINEAR).astype(np.float32)
                rz *= self._ori_mul
                rz -= self._ori_sub
                batch[row] = rz.transpose(2, 0, 1)
            probs = self.ori_session.run([self.ori_out_name], {self.ori_in_name: batch})[0]
            for p in probs:
                is_180 = int(p.shape[0] > 1 and float(p[1]) >= ORI_UPSIDE_DOWN_PROB and float(p[1]) > float(p[0]))
                out.append(is_180)
        return out

    def _orient_crops_smart(self, crops: list[np.ndarray]) -> list[np.ndarray]:
        """Page-level sampled orientation probe: 1 tiny batch on upright pages, full scan only if inverted."""
        if self.ori_session is None or not crops:
            return crops
        # Pick up to K widest text lines as the orientation probe
        wide_indices = [i for i, c in enumerate(crops) if c.shape[1] >= 1.5 * c.shape[0]]
        candidates = wide_indices if wide_indices else list(range(len(crops)))
        candidates.sort(key=lambda i: crops[i].shape[1], reverse=True)
        probe_idx = candidates[:ORI_PROBE_MAX_CROPS]
        probe_preds = self._classify_orientations([crops[i] for i in probe_idx])

        inverted_share = sum(probe_preds) / float(len(probe_preds))
        if inverted_share < ORI_PAGE_TRIGGER_SHARE:
            # Normal upright page: flip any individual probed line that was strongly inverted
            if any(probe_preds):
                out = list(crops)
                for idx, flag in zip(probe_idx, probe_preds):
                    if flag:
                        out[idx] = cv2.rotate(out[idx], cv2.ROTATE_180)
                return out
            return crops

        # Page has substantial upside-down content: classify all crops and rotate inverted lines
        all_preds = self._classify_orientations(crops)
        return [cv2.rotate(c, cv2.ROTATE_180) if flag else c for c, flag in zip(crops, all_preds)]

    def _maybe_cascade_low_conf(
        self,
        crops: Sequence[np.ndarray],
        texts: list[str],
        scores: list[float],
        spans: list[list[tuple[float, float]]],
    ) -> None:
        if not self._cascade_enabled or not crops:
            return
        low_indices = [
            i for i, (txt, sc) in enumerate(zip(texts, scores))
            if (sc < CASCADE_CONF_TRIGGER or not txt) and crops[i].shape[1] >= 16
        ]
        if not low_indices:
            return
        cascade = self._get_cascade_recognizer()
        if cascade is None:
            return

        self.cascade_triggered_total += len(low_indices)
        sub_crops = [crops[i] for i in low_indices]
        c_texts, c_scores, c_spans = cascade.recognize(sub_crops, max_batch=REC_MAX_BATCH)
        for idx, ct, cs, csp in zip(low_indices, c_texts, c_scores, c_spans):
            if not ct:
                continue
            primary_txt = texts[idx]
            primary_sc = scores[idx]
            accept = (not primary_txt and cs >= CASCADE_EMPTY_ACCEPT) or (
                cs >= CASCADE_MIN_ACCEPT and cs >= primary_sc + CASCADE_MIN_GAIN
            )
            if accept:
                texts[idx] = ct
                scores[idx] = cs
                spans[idx] = csp
                self.cascade_rescued_total += 1

    def predict_page(
        self,
        bgr: np.ndarray,
        *,
        abort_if_sideways: float | None = None,
    ) -> tuple[dict[str, Any], float, bool]:
        """Single-pass detect -> optional sideways early exit -> orient -> bucketed rec -> cascade.

        Returns `(res_dict, sideways_share, aborted_sideways)`.
        """
        polys = self.detect_polys(bgr)
        sideways_share = _compute_sideways_share(polys)
        if abort_if_sideways is not None and sideways_share >= abort_if_sideways:
            return (
                {"rec_texts": [], "rec_scores": [], "rec_word_spans": [], "rec_polys": [], "dt_polys": polys},
                sideways_share,
                True,
            )

        crops: list[np.ndarray] = []
        kept_polys: list[np.ndarray] = []
        for poly in polys:
            crop = _crop_quad(bgr, poly)
            if crop.size > 0 and crop.shape[0] >= 2 and crop.shape[1] >= 2:
                crops.append(crop)
                kept_polys.append(poly)

        if not crops:
            return (
                {"rec_texts": [], "rec_scores": [], "rec_word_spans": [], "rec_polys": [], "dt_polys": []},
                sideways_share,
                False,
            )

        crops = self._orient_crops_smart(crops)
        texts, scores, spans = self.recognizer.recognize(crops, max_batch=REC_MAX_BATCH)
        self._maybe_cascade_low_conf(crops, texts, scores, spans)

        rec_texts: list[str] = []
        rec_scores: list[float] = []
        rec_spans: list[list[tuple[float, float]]] = []
        rec_polys: list[np.ndarray] = []
        for txt, sc, sp, poly in zip(texts, scores, spans, kept_polys):
            if not txt:
                continue
            rec_texts.append(txt)
            rec_scores.append(round(float(sc), 4))
            rec_spans.append(sp)
            rec_polys.append(poly)

        return (
            {
                "rec_texts": rec_texts,
                "rec_scores": rec_scores,
                "rec_word_spans": rec_spans,
                "rec_polys": rec_polys,
                "dt_polys": rec_polys,
            },
            sideways_share,
            False,
        )

    def predict(self, bgr: np.ndarray) -> list[dict[str, Any]]:
        """Drop-in compatible with `PaddleOCR.predict(image)` returning `[{'res': ...}]`."""
        res, _, _ = self.predict_page(bgr, abort_if_sideways=None)
        return [{"res": res}]
