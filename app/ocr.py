"""Digital PDF text layer inspector, OpenCV image restoration (deskew/perspective/CLAHE glare), and the PaddleOCR runner.

Which PaddleOCR models are loaded is decided in app.ocr_engines."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import fitz
import numpy as np

from app.config import settings
from app.mixed_pdf import inspect_images
from app.ocr_gpu import is_gpu_memory_error
from app.ocr_runtime import LoadedOcr, load_cpu_copy, load_ocr
from app.raster_pages import read_rgb_page
from app.worker_status import worker_status
from app.page_quality import (
    DESKEW_MAX_DEG,
    DESKEW_MIN_DEG,
    DESKEW_MIN_INLIER_RATIO,
    GEOMETRY_PROXY_MAX_SIDE,
    LOW_RESOLUTION_MIN_SIDE,
    SCALE_FLOOR_MAX_FACTOR,
    SCALE_FLOOR_MAX_LONG,
    SCALE_FLOOR_MIN_SIDE,
    SCALE_FLOOR_TARGET_SIDE,
    PageQualityMetrics,
    affine_to_homography,
    estimate_skew_irls,
    identity_transform,
    measure_page_quality,
    quarter_turn_transform,
    scale_transform,
    validate_quad_homography,
)
from app.security import get_safe_logger

_OCR_LOCK = threading.Lock()
_OCR_INSTANCE: LoadedOcr | None = None
logger = get_safe_logger("docintel.ocr")
DIGITAL_TEXT_MIN_QUALITY = 0.75
OCR_RENDER_DPI = 200


@dataclass
class OCRWord:
    text: str
    bbox: list[float]  # [x1, y1, x2, y2]
    confidence: float = 0.99


@dataclass
class PreprocessResult:
    image: np.ndarray
    rotation_deg: int = 0
    skew_deg: float = 0.0
    perspective_corrected: bool = False
    blur_score: float = 0.0
    low_resolution: bool = False
    quality: PageQualityMetrics | None = None
    applied_steps: tuple[str, ...] = ()
    transform_matrix: list[list[float]] = field(default_factory=lambda: identity_transform().tolist())


@dataclass
class PageInspectionResult:
    page_num: int
    extraction_method: str  # 'digital_text' | 'paddleocr_ppocrv5'
    text_quality_score: float
    words: list[OCRWord] = field(default_factory=list)
    full_text: str = ""
    rotation_deg: int = 0
    skew_deg: float = 0.0
    perspective_corrected: bool = False
    rendered_image: np.ndarray | None = None
    processing_ms: float = 0.0
    low_resolution: bool = False
    # Width and height of the space the word boxes live in: pixels of the reading image for a
    # scan, PDF points for a text layer. None for pages cached before this was recorded.
    page_size: tuple[float, float] | None = None
    quality_metrics: dict[str, Any] | None = None
    applied_preprocess: tuple[str, ...] = ()
    transform_matrix: list[list[float]] | None = None


def _ocr_page_text(words: list[OCRWord]) -> str:
    lines: list[list[str]] = []
    line_y: float | None = None
    for word in words:
        y = round(word.bbox[1] / 12.0)
        if line_y is None or y != line_y:
            lines.append([])
            line_y = y
        lines[-1].append(word.text)
    return "\n".join(" ".join(line) for line in lines)


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _try_perspective_warp(img: np.ndarray) -> tuple[np.ndarray, bool, np.ndarray]:
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    long_side = max(h, w, 1)
    proxy_scale = float(GEOMETRY_PROXY_MAX_SIDE) / float(long_side) if long_side > GEOMETRY_PROXY_MAX_SIDE else 1.0
    work_gray = (
        cv2.resize(gray, None, fx=proxy_scale, fy=proxy_scale, interpolation=cv2.INTER_AREA)
        if proxy_scale < 1.0
        else gray
    )
    ph, pw = work_gray.shape[:2]
    blurred = cv2.GaussianBlur(work_gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img, False, identity_transform()

    largest = max(contours, key=cv2.contourArea)
    area_ratio = cv2.contourArea(largest) / float(pw * ph)
    if area_ratio < 0.35 or area_ratio > 0.96:
        return img, False, identity_transform()

    peri = cv2.arcLength(largest, True)
    approx = cv2.approxPolyDP(largest, 0.02 * peri, True)
    if len(approx) != 4:
        return img, False, identity_transform()

    pts_full = approx.reshape(4, 2).astype("float32") / float(proxy_scale)
    rect = _order_quad_points(pts_full)
    (tl, tr, br, bl) = rect
    width_a = float(np.linalg.norm(br - bl))
    width_b = float(np.linalg.norm(tr - tl))
    max_w = max(int(width_a), int(width_b))
    height_a = float(np.linalg.norm(tr - br))
    height_b = float(np.linalg.norm(tl - bl))
    max_h = max(int(height_a), int(height_b))
    if max_w < 120 or max_h < 80:
        return img, False, identity_transform()

    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype="float32",
    )
    matrix = cv2.getPerspectiveTransform(rect, dst)
    if not validate_quad_homography(rect, dst, matrix):
        return img, False, identity_transform()
    warped = cv2.warpPerspective(img, matrix, (max_w, max_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped, True, np.asarray(matrix, dtype=np.float64)


def _estimate_and_deskew(img: np.ndarray) -> tuple[np.ndarray, float, np.ndarray]:
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    long_side = max(h, w, 1)
    proxy_scale = 960.0 / float(long_side) if long_side > 960 else 1.0
    work_gray = (
        cv2.resize(gray, None, fx=proxy_scale, fy=proxy_scale, interpolation=cv2.INTER_AREA)
        if proxy_scale < 1.0
        else gray
    )
    pw = work_gray.shape[1]
    block_size = max(15, int(round(25 * proxy_scale)) | 1)
    close_w = max(13, int(round(25 * proxy_scale)))
    inv = cv2.adaptiveThreshold(work_gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block_size, 15)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_w, 3))
    connected = cv2.morphologyEx(inv, cv2.MORPH_CLOSE, kernel)

    lines = cv2.HoughLinesP(
        connected,
        1,
        np.pi / 180.0,
        threshold=max(50, int(round(80 * proxy_scale))),
        minLineLength=max(40, pw // 6),
        maxLineGap=max(10, int(round(20 * proxy_scale))),
    )
    angles: list[float] = []
    lengths: list[float] = []
    if lines is not None:
        for ln in lines[:, 0]:
            x1, y1, x2, y2 = ln
            dx = float(x2 - x1)
            dy = float(y2 - y1)
            if abs(dx) < 10:
                continue
            ang = float(np.degrees(np.arctan2(dy, dx)))
            if -DESKEW_MAX_DEG <= ang <= DESKEW_MAX_DEG:
                angles.append(ang)
                lengths.append(float(np.hypot(dx, dy)))

    if not angles:
        return img, 0.0, identity_transform()

    # Robust length-weighted Huber IRLS when enough line segments exist, else median fallback
    if len(angles) >= 3:
        angle_est, inlier_ratio = estimate_skew_irls(angles, lengths)
        if inlier_ratio < DESKEW_MIN_INLIER_RATIO:
            return img, 0.0, identity_transform()
    else:
        angle_est = float(np.median(angles))

    if abs(angle_est) < DESKEW_MIN_DEG:
        return img, 0.0, identity_transform()

    center = (w / 2.0, h / 2.0)
    rot_mat = cv2.getRotationMatrix2D(center, angle_est, 1.0)
    deskewed = cv2.warpAffine(img, rot_mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return deskewed, round(angle_est, 2), affine_to_homography(rot_mat)


def preprocess_document_image(bgr_image: np.ndarray) -> PreprocessResult:
    """Adaptive quality-gated restoration (proxy geometry, post-warp scale floor, gated CLAHE/sharpen)."""
    work = bgr_image.copy()
    rotation_deg = 0
    transform = identity_transform()
    steps: list[str] = []

    h0, w0 = work.shape[:2]

    work, persp, persp_mat = _try_perspective_warp(work)
    if persp:
        transform = persp_mat @ transform
        steps.append("perspective_warp")

    work, skew_deg, skew_mat = _estimate_and_deskew(work)
    if abs(skew_deg) > 0.0:
        transform = skew_mat @ transform
        steps.append(f"deskew_{skew_deg:+.2f}deg")

    # Post-warp scale normalization: brings low-res cards AND cropped perspective cards
    # up to the detector/recognizer training resolution floor without exploding full A4 pages.
    hw_h, hw_w = work.shape[:2]
    if min(hw_h, hw_w) < SCALE_FLOOR_MIN_SIDE and max(hw_h, hw_w) < SCALE_FLOOR_MAX_LONG:
        factor = max(1.6, min(SCALE_FLOOR_MAX_FACTOR, float(SCALE_FLOOR_TARGET_SIDE) / float(max(min(hw_h, hw_w), 1))))
        if factor > 1.05:
            work = cv2.resize(work, None, fx=factor, fy=factor, interpolation=cv2.INTER_LANCZOS4)
            transform = scale_transform(work.shape[1] / float(max(hw_w, 1)), work.shape[0] / float(max(hw_h, 1))) @ transform
            steps.append(f"upscale_{factor:.2f}x")

    quality = measure_page_quality(work)
    restored = work

    # Apply LAB L-channel CLAHE only when illumination unevenness, glare, or low contrast demands it
    if quality.needs_clahe:
        lab = cv2.cvtColor(restored, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_eq = clahe.apply(l_chan)
        restored = cv2.cvtColor(cv2.merge((l_eq, a_chan, b_chan)), cv2.COLOR_LAB2BGR)
        steps.append("clahe_lab")

    blur_var = quality.blur_laplacian
    if quality.needs_sharpen:
        gaussian = cv2.GaussianBlur(restored, (0, 0), sigmaX=1.2)
        restored = cv2.addWeighted(restored, 1.55, gaussian, -0.55, 0)
        steps.append("unsharp_mask")

    return PreprocessResult(
        image=restored,
        rotation_deg=rotation_deg,
        skew_deg=skew_deg,
        perspective_corrected=persp,
        blur_score=round(blur_var, 2),
        low_resolution=min(h0, w0) < LOW_RESOLUTION_MIN_SIDE,
        quality=quality,
        applied_steps=tuple(steps),
        transform_matrix=np.round(transform, 6).tolist(),
    )


def _get_paddle_ocr() -> Any:
    """The loaded OCR pipeline. Loaded once per process; see app.ocr_runtime for the backend choice."""
    global _OCR_INSTANCE
    if _OCR_INSTANCE is None:
        with _OCR_LOCK:
            if _OCR_INSTANCE is None:
                _OCR_INSTANCE = load_ocr()
    return _OCR_INSTANCE.pipeline


def warm_up_gpu() -> None:
    """Exercise detection and recognition before the GPU worker may claim any job."""
    image = np.full((128, 480, 3), 255, np.uint8)
    cv2.putText(image, "TEST 1234", (28, 86), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 0), 4, cv2.LINE_AA)
    # Call the actual pipeline directly so an out-of-memory retry cannot mask a failed probe.
    result = _get_paddle_ocr().predict(image)
    if loaded_ocr_device() != "gpu" or not result[0]["res"]["rec_scores"]:
        raise RuntimeError("Uji OCR GPU tidak menghasilkan deteksi dan pengenalan.")


def use_ocr_engine(engine_key: str) -> None:
    """Switch the engine for this process. The models of the previous one are dropped and reloaded on next use."""
    global _OCR_INSTANCE
    with _OCR_LOCK:
        if settings.ocr_engine != engine_key or _OCR_INSTANCE is None:
            settings.ocr_engine = engine_key
            _OCR_INSTANCE = None


def loaded_ocr_backend() -> str | None:
    """"onnxruntime" or "paddle" once the models are loaded, None before that."""
    return _OCR_INSTANCE.backend if _OCR_INSTANCE is not None else None


def loaded_ocr_device() -> str | None:
    """"cpu" or "gpu" once the models are loaded, None before that."""
    return _OCR_INSTANCE.device if _OCR_INSTANCE is not None else None


def loaded_ocr_precision() -> str | None:
    """"fp16" or "fp32" once the models are loaded, None before that."""
    return _OCR_INSTANCE.precision if _OCR_INSTANCE is not None else None


def reader_configuration(worker_id: str | None = None) -> tuple[str, str]:
    """Prefer the assigned Docker worker over the API's CPU and the latest deployment."""
    device, _, suffix = (worker_id or "").partition("-")
    precision = suffix.partition("-")[0]
    if device == "cpu":
        return "cpu", "fp32"
    if device == "gpu" and precision in {"fp16", "fp32"}:
        return device, precision
    report = worker_status()
    if report:
        return report.device, report.precision
    device = loaded_ocr_device() or settings.ocr_device
    return device, "fp32" if device == "cpu" else loaded_ocr_precision() or settings.ocr_precision


_GPU_FALLBACK_PAGES = 0


def gpu_fallback_pages() -> int:
    """How many reads in this process did not fit on the graphics card and were done on the processor."""
    return _GPU_FALLBACK_PAGES


def _predict(image: np.ndarray) -> Any:
    """Run the loaded OCR. A page too large for the card is read again on the processor instead of failing."""
    global _GPU_FALLBACK_PAGES
    pipeline = _get_paddle_ocr()
    loaded = _OCR_INSTANCE
    try:
        return pipeline.predict(image)
    except Exception as exc:
        if loaded is None or loaded.device != "gpu" or not is_gpu_memory_error(exc):
            raise
    with _OCR_LOCK:
        if loaded.cpu_fallback is None:
            loaded.cpu_fallback = load_cpu_copy(loaded)
        _GPU_FALLBACK_PAGES += 1
    logger.warning("Halaman tidak muat di memori kartu grafis; dibaca ulang di prosesor (ke-%d).", _GPU_FALLBACK_PAGES)
    return loaded.cpu_fallback.predict(image)


def _predict_page(image: np.ndarray, *, abort_if_sideways: float | None = None) -> tuple[dict[str, Any], float, bool] | None:
    """Single-pass fast OCR execution when the loaded pipeline supports `predict_page`, with GPU OOM fallback."""
    global _GPU_FALLBACK_PAGES
    pipeline = _get_paddle_ocr()
    if not hasattr(pipeline, "predict_page"):
        return None
    loaded = _OCR_INSTANCE
    try:
        return pipeline.predict_page(image, abort_if_sideways=abort_if_sideways)
    except Exception as exc:
        if loaded is None or loaded.device != "gpu" or not is_gpu_memory_error(exc):
            raise
    with _OCR_LOCK:
        if loaded.cpu_fallback is None:
            loaded.cpu_fallback = load_cpu_copy(loaded)
        _GPU_FALLBACK_PAGES += 1
    logger.warning("Halaman tidak muat di memori kartu grafis; dibaca ulang di prosesor (ke-%d).", _GPU_FALLBACK_PAGES)
    return loaded.cpu_fallback.predict_page(image, abort_if_sideways=abort_if_sideways)


SIDEWAYS_BOX_SHARE = 0.5
SIDEWAYS_MIN_BOXES = 6


def _turn_sideways_page(prep: PreprocessResult) -> tuple[list[OCRWord], PreprocessResult]:
    """Read both 90 CW and 270 CW quarter turns at full size and keep the higher-confidence turn."""
    best: tuple[float, list[OCRWord], np.ndarray, int] | None = None
    for degrees, code in ((90, cv2.ROTATE_90_CLOCKWISE), (270, cv2.ROTATE_90_COUNTERCLOCKWISE)):
        turned = cv2.rotate(prep.image, code)
        turned_words, _, quality = _ocr_words(turned)
        if best is None or quality > best[0]:
            best = (quality, turned_words, turned, degrees)
    assert best is not None
    pre_h, pre_w = prep.image.shape[:2]
    _, words, prep.image, prep.rotation_deg = best
    rot_h = quarter_turn_transform(pre_w, pre_h, prep.rotation_deg)
    composed = rot_h @ np.asarray(prep.transform_matrix, dtype=np.float64)
    prep.transform_matrix = np.round(composed, 6).tolist()
    prep.applied_steps = (*prep.applied_steps, f"rotate_{prep.rotation_deg}deg")
    return words, prep


def run_paddle_ocr_on_image(bgr_image: np.ndarray, enable_preprocess: bool = True) -> tuple[list[OCRWord], PreprocessResult]:
    if enable_preprocess:
        prep = preprocess_document_image(bgr_image)
    else:
        prep = PreprocessResult(image=bgr_image)

    # Single-pass fast path: detects once, aborts before rec only when sideways
    page_out = _predict_page(prep.image, abort_if_sideways=SIDEWAYS_BOX_SHARE if enable_preprocess else None)
    if page_out is not None:
        res_dict, _, aborted_sideways = page_out
        if aborted_sideways:
            return _turn_sideways_page(prep)
        words, _, _ = _words_from_ocr_lists(
            res_dict.get("rec_texts", []),
            res_dict.get("rec_scores", []),
            res_dict.get("rec_polys", res_dict.get("dt_polys", [])),
            res_dict.get("rec_word_spans", []),
        )
        return words, prep

    if enable_preprocess and _detect_sideways_share(prep.image) >= SIDEWAYS_BOX_SHARE:
        return _turn_sideways_page(prep)
    words, _, _ = _ocr_words(prep.image)
    return words, prep


def _detect_sideways_share(image: np.ndarray) -> float:
    """Share of text boxes that stand upright, from text detection alone on a small copy (about 1 s)."""
    try:
        ocr = _get_paddle_ocr()
        scale = min(1.0, 900.0 / max(image.shape[:2]))
        small = image if scale >= 1.0 else cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if hasattr(ocr, "detect_polys"):
            polys = ocr.detect_polys(small)
        else:
            inner = getattr(ocr.paddlex_pipeline, "_pipeline", ocr.paddlex_pipeline)
            polys = list(inner.text_det_model.predict(small))[0]["dt_polys"]
    except Exception:  # noqa: BLE001 - orientation is a best-effort improvement
        return 0.0
    if len(polys) < SIDEWAYS_MIN_BOXES:
        return 0.0
    upright = 0
    for poly in polys:
        pts = np.asarray(poly, dtype=float)
        upright += int(np.ptp(pts[:, 1]) > 1.5 * np.ptp(pts[:, 0]))
    return upright / len(polys)


def _words_from_ocr_lists(
    rec_texts: list[Any],
    rec_scores: list[Any],
    dt_polys: list[Any],
    rec_word_spans: list[Any],
) -> tuple[list[OCRWord], float, float]:
    """Convert raw OCR line predictions into reading-order OCRWord tokens, sideways share, and quality score."""
    words: list[OCRWord] = []
    boxes = 0
    upright = 0
    quality = 0.0

    for idx, raw_txt in enumerate(rec_texts):
        txt = str(raw_txt).strip()
        if not txt:
            continue
        score = float(rec_scores[idx]) if idx < len(rec_scores) else 0.85
        if idx < len(dt_polys):
            poly = np.asarray(dt_polys[idx], dtype=float)
            x1, y1 = float(np.min(poly[:, 0])), float(np.min(poly[:, 1]))
            x2, y2 = float(np.max(poly[:, 0])), float(np.max(poly[:, 1]))
        else:
            x1, y1, x2, y2 = 0.0, 0.0, 10.0, 10.0

        boxes += 1
        upright += int((y2 - y1) > 1.5 * (x2 - x1))
        if sum(ch.isalpha() for ch in txt) >= 3:
            quality += score

        # Split multi-word OCR line boxes using exact CTC word spans when available,
        # otherwise proportionally by token character length
        parts = txt.split()
        spans = rec_word_spans[idx] if idx < len(rec_word_spans) else []
        if len(parts) <= 1:
            words.append(OCRWord(text=txt, bbox=[round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)], confidence=round(score, 4)))
        elif len(spans) == len(parts):
            span_w = max(x2 - x1, 1.0)
            for p, (s0, s1) in zip(parts, spans):
                wx1 = x1 + span_w * float(s0)
                wx2 = max(wx1 + 1.0, x1 + span_w * float(s1))
                words.append(
                    OCRWord(
                        text=p,
                        bbox=[round(wx1, 1), round(y1, 1), round(wx2, 1), round(y2, 1)],
                        confidence=round(score, 4),
                    )
                )
        else:
            total_chars = max(sum(len(p) for p in parts), 1)
            cur_x = x1
            span_w = max(x2 - x1, 1.0)
            for p in parts:
                pw = span_w * (len(p) / total_chars)
                words.append(
                    OCRWord(
                        text=p,
                        bbox=[round(cur_x, 1), round(y1, 1), round(cur_x + pw, 1), round(y2, 1)],
                        confidence=round(score, 4),
                    )
                )
                cur_x += pw

    words.sort(key=lambda w: (round(w.bbox[1] / 12.0), w.bbox[0]))
    sideways_share = upright / boxes if boxes >= SIDEWAYS_MIN_BOXES else 0.0
    return words, sideways_share, quality


def _ocr_words(image: np.ndarray) -> tuple[list[OCRWord], float, float]:
    """OCR one image. Returns words, the share of upright (sideways-text) boxes, and a quality score.

    The quality score is the summed confidence of lines that contain a real word, so a rotation that
    yields more confidently read text wins over one that yields a few lucky fragments.
    """
    page_out = _predict_page(image, abort_if_sideways=None)
    if page_out is not None:
        res_dict, _, _ = page_out
        return _words_from_ocr_lists(
            res_dict.get("rec_texts", []),
            res_dict.get("rec_scores", []),
            res_dict.get("rec_polys", res_dict.get("dt_polys", [])),
            res_dict.get("rec_word_spans", []),
        )

    preds = _predict(image)
    all_texts: list[Any] = []
    all_scores: list[Any] = []
    all_polys: list[Any] = []
    all_spans: list[Any] = []

    for res in preds:
        data = res.json.get("res", res.json) if hasattr(res, "json") and isinstance(res.json, dict) else {}
        if not data and isinstance(res, dict):
            data = res.get("res", res)
        rec_texts = data.get("rec_texts", [])
        rec_scores = data.get("rec_scores", [])
        rec_word_spans = data.get("rec_word_spans", [])
        dt_polys = data.get("rec_polys")
        if dt_polys is None:
            dt_polys = data.get("dt_polys", [])
        all_texts.extend(rec_texts)
        all_scores.extend(rec_scores)
        all_polys.extend(dt_polys)
        all_spans.extend(rec_word_spans)

    return _words_from_ocr_lists(all_texts, all_scores, all_polys, all_spans)


def reocr_field_crop(bgr_image: np.ndarray, bbox: list[float]) -> tuple[str, float]:
    """Targeted 2.5x upscaled crop re-OCR for ambiguous digits (e.g., NIK or certificate number)."""
    h, w = bgr_image.shape[:2]
    pad_x, pad_y = 10, 6
    x1 = max(int(bbox[0]) - pad_x, 0)
    y1 = max(int(bbox[1]) - pad_y, 0)
    x2 = min(int(bbox[2]) + pad_x, w)
    y2 = min(int(bbox[3]) + pad_y, h)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return "", 0.0

    crop = bgr_image[y1:y2, x1:x2]
    upscaled = cv2.resize(crop, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(upscaled, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4))
    enhanced = cv2.cvtColor(clahe.apply(gray), cv2.COLOR_GRAY2BGR)

    words, _ = run_paddle_ocr_on_image(enhanced, enable_preprocess=False)
    if not words:
        return "", 0.0
    joined = "".join(w_item.text for w_item in words).lstrip(":").strip()
    avg_conf = sum(w_item.confidence for w_item in words) / len(words)
    return joined, round(avg_conf, 4)


def _score_digital_text_layer(raw_words: list[tuple[Any, ...]]) -> float:
    if len(raw_words) < 6:
        return 0.0
    total_chars = 0
    valid_chars = 0
    garbled = 0
    for item in raw_words:
        token = str(item[4])
        for ch in token:
            total_chars += 1
            if ch == "\ufffd" or ord(ch) < 9:
                garbled += 1
            elif ch.isalnum() or ch in ".,:/-()&% ":
                valid_chars += 1
    if total_chars < 15:
        return 0.0
    if garbled / total_chars > 0.05:
        return 0.2
    return round(min(1.0, valid_chars / total_chars), 4)


def prepare_ocr_for_page(file_bytes: bytes, page_index: int, mime_type: str) -> None:
    """Load the worker's shared model before timing its first raster page."""
    if _OCR_INSTANCE is not None:
        return
    if mime_type == "application/pdf" or file_bytes.startswith(b"%PDF-"):
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            if _score_digital_text_layer(doc[page_index].get_text("words")) >= DIGITAL_TEXT_MIN_QUALITY:
                return
    _get_paddle_ocr()


def _is_pdf(file_bytes: bytes, mime_type: str) -> bool:
    return mime_type == "application/pdf" or file_bytes.startswith(b"%PDF-")


def _decode_image(file_bytes: bytes, page_index: int = 0) -> np.ndarray:
    # JPEG keeps the original decoder. Match preview transparency and bit depth for other formats.
    if page_index == 0 and file_bytes.startswith(b"\xff\xd8\xff"):
        bgr = cv2.imdecode(np.frombuffer(file_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is not None:
            return bgr
    with read_rgb_page(file_bytes, page_index) as rgb:
        return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)


def _render_pdf_page(page: Any, dpi: int = OCR_RENDER_DPI) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _size_of(image: np.ndarray) -> tuple[float, float]:
    return (float(image.shape[1]), float(image.shape[0]))


def render_reading_image(file_bytes: bytes, page_index: int, mime_type: str, rotation_deg: int = 0) -> np.ndarray:
    """The image the OCR read for a scanned page: rendered, straightened, and turned the same way.

    No text is read here, so it is cheap. `rotation_deg` is the quarter turn the page got at ingest
    (stored on the page row); with it the result has the geometry the stored word boxes refer to.
    """
    if _is_pdf(file_bytes, mime_type):
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            bitmap = _render_pdf_page(doc[page_index])
    else:
        bitmap = _decode_image(file_bytes, page_index)
    image = preprocess_document_image(bitmap).image
    turn = {90: cv2.ROTATE_90_CLOCKWISE, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(rotation_deg)
    return cv2.rotate(image, turn) if turn is not None else image


def inspect_pdf_page_or_ocr(
    file_bytes: bytes,
    page_index: int = 0,
    mime_type: str = "application/pdf",
    enable_preprocess: bool = True,
) -> PageInspectionResult:
    """Inspect a PDF page's digital text layer first; fallback to PP-OCRv5 mobile if scanned or poor quality."""
    t0 = time.perf_counter()

    if not _is_pdf(file_bytes, mime_type):
        words, prep = run_paddle_ocr_on_image(_decode_image(file_bytes, page_index), enable_preprocess=enable_preprocess)
        full_text = _ocr_page_text(words)
        return PageInspectionResult(
            page_num=page_index + 1,
            extraction_method="paddleocr_ppocrv5",
            text_quality_score=0.0,
            words=words,
            full_text=full_text,
            rotation_deg=prep.rotation_deg,
            skew_deg=prep.skew_deg,
            perspective_corrected=prep.perspective_corrected,
            rendered_image=prep.image,
            low_resolution=prep.low_resolution,
            page_size=_size_of(prep.image),
            processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            quality_metrics=prep.quality.to_dict() if prep.quality is not None else None,
            applied_preprocess=prep.applied_steps,
            transform_matrix=prep.transform_matrix,
        )

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        page = doc[page_index]
        raw_words = page.get_text("words")
        quality = _score_digital_text_layer(raw_words)

        usable = quality >= DIGITAL_TEXT_MIN_QUALITY
        overlay = inspect_images(page, raw_words) if usable and settings.workflow_enabled else None
        if usable and overlay is None:
            words = [
                OCRWord(
                    text=str(w[4]),
                    bbox=[round(float(w[0]), 1), round(float(w[1]), 1), round(float(w[2]), 1), round(float(w[3]), 1)],
                    confidence=0.99,
                )
                for w in raw_words
                if str(w[4]).strip()
            ]
            full_text = page.get_text("text").strip()
            return PageInspectionResult(
                page_num=page_index + 1,
                extraction_method="digital_text",
                text_quality_score=quality,
                words=words,
                full_text=full_text,
                page_size=(float(page.rect.width), float(page.rect.height)),
                processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        bgr = _render_pdf_page(page)
    finally:
        doc.close()

    try:
        words, prep = run_paddle_ocr_on_image(bgr, enable_preprocess=enable_preprocess)
    except FileNotFoundError:
        if overlay is None:
            raise
        # Keep the readable header as evidence but never release an unread raster.
        prep = preprocess_document_image(bgr) if enable_preprocess else PreprocessResult(image=bgr)
        words = []
        prep.applied_steps = (*prep.applied_steps, "ocr_unavailable")
    if overlay is not None:
        words, extra = overlay.merge(words, prep, OCR_RENDER_DPI)
        full_text = "\n".join(filter(None, (overlay.text, _ocr_page_text(extra))))
        prep.applied_steps = (*prep.applied_steps, "hybrid_pdf" if extra else "hybrid_unread")
    else:
        full_text = _ocr_page_text(words)
    return PageInspectionResult(
        page_num=page_index + 1,
        extraction_method="paddleocr_ppocrv5",
        text_quality_score=quality,
        words=words,
        full_text=full_text,
        rotation_deg=prep.rotation_deg,
        skew_deg=prep.skew_deg,
        perspective_corrected=prep.perspective_corrected,
        rendered_image=prep.image,
        low_resolution=prep.low_resolution,
        page_size=_size_of(prep.image),
        processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        quality_metrics=prep.quality.to_dict() if prep.quality is not None else None,
        applied_preprocess=prep.applied_steps,
        transform_matrix=prep.transform_matrix,
    )


def crop_evidence_png(bgr_image: np.ndarray | None, bbox: list[float] | None) -> bytes | None:
    if bgr_image is None or not bbox or len(bbox) != 4:
        return None
    h, w = bgr_image.shape[:2]
    x1 = max(int(bbox[0]) - 8, 0)
    y1 = max(int(bbox[1]) - 6, 0)
    x2 = min(int(bbox[2]) + 8, w)
    y2 = min(int(bbox[3]) + 6, h)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    ok, encoded = cv2.imencode(".png", bgr_image[y1:y2, x1:x2])
    return encoded.tobytes() if ok else None
