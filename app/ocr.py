"""Digital PDF text layer inspector, OpenCV image restoration (deskew/perspective/CLAHE glare), and PaddleOCR PP-OCRv5 mobile runner."""

from __future__ import annotations

import io
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import fitz
import numpy as np
from PIL import Image

from app.config import settings

_OCR_LOCK = threading.Lock()
_OCR_INSTANCE: Any = None
DIGITAL_TEXT_MIN_QUALITY = 0.75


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


def _try_perspective_warp(img: np.ndarray) -> tuple[np.ndarray, bool]:
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img, False

    largest = max(contours, key=cv2.contourArea)
    area_ratio = cv2.contourArea(largest) / float(w * h)
    if area_ratio < 0.35 or area_ratio > 0.96:
        return img, False

    peri = cv2.arcLength(largest, True)
    approx = cv2.approxPolyDP(largest, 0.02 * peri, True)
    if len(approx) != 4:
        return img, False

    rect = _order_quad_points(approx.reshape(4, 2).astype("float32"))
    (tl, tr, br, bl) = rect
    width_a = float(np.linalg.norm(br - bl))
    width_b = float(np.linalg.norm(tr - tl))
    max_w = max(int(width_a), int(width_b))
    height_a = float(np.linalg.norm(tr - br))
    height_b = float(np.linalg.norm(tl - bl))
    max_h = max(int(height_a), int(height_b))
    if max_w < 120 or max_h < 80:
        return img, False

    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype="float32",
    )
    matrix = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(img, matrix, (max_w, max_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped, True


def _estimate_and_deskew(img: np.ndarray) -> tuple[np.ndarray, float]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
    connected = cv2.morphologyEx(inv, cv2.MORPH_CLOSE, kernel)

    lines = cv2.HoughLinesP(connected, 1, np.pi / 180.0, threshold=80, minLineLength=max(60, img.shape[1] // 6), maxLineGap=20)
    angles: list[float] = []
    if lines is not None:
        for ln in lines[:, 0]:
            x1, y1, x2, y2 = ln
            dx = float(x2 - x1)
            dy = float(y2 - y1)
            if abs(dx) < 10:
                continue
            ang = float(np.degrees(np.arctan2(dy, dx)))
            if -20.0 <= ang <= 20.0:
                angles.append(ang)

    if not angles:
        return img, 0.0

    median_angle = float(np.median(angles))
    if abs(median_angle) < 0.35:
        return img, 0.0

    h, w = img.shape[:2]
    center = (w / 2.0, h / 2.0)
    rot_mat = cv2.getRotationMatrix2D(center, median_angle, 1.0)
    deskewed = cv2.warpAffine(img, rot_mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return deskewed, round(median_angle, 2)


# Below this short side, characters are a few pixels tall and OCR returns confident but wrong text.
LOW_RESOLUTION_MIN_SIDE = 320


def preprocess_document_image(bgr_image: np.ndarray) -> PreprocessResult:
    """Correct perspective, rotation/skew, specular glare (CLAHE), and mild defocus blur."""
    work = bgr_image.copy()
    rotation_deg = 0

    h0, w0 = work.shape[:2]
    if min(h0, w0) < 520 and max(h0, w0) < 900:
        work = cv2.resize(work, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)

    work, persp = _try_perspective_warp(work)
    work, skew_deg = _estimate_and_deskew(work)

    # Normalize uneven illumination and glare via LAB L-channel CLAHE
    lab = cv2.cvtColor(work, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_chan)
    restored = cv2.cvtColor(cv2.merge((l_eq, a_chan, b_chan)), cv2.COLOR_LAB2BGR)

    gray_check = cv2.cvtColor(restored, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray_check, cv2.CV_64F).var())
    if blur_var < 220.0:
        gaussian = cv2.GaussianBlur(restored, (0, 0), sigmaX=1.2)
        restored = cv2.addWeighted(restored, 1.55, gaussian, -0.55, 0)

    return PreprocessResult(
        image=restored,
        rotation_deg=rotation_deg,
        skew_deg=skew_deg,
        perspective_corrected=persp,
        blur_score=round(blur_var, 2),
        low_resolution=min(h0, w0) < LOW_RESOLUTION_MIN_SIDE,
    )


def _get_paddle_ocr() -> Any:
    global _OCR_INSTANCE
    if _OCR_INSTANCE is not None:
        return _OCR_INSTANCE
    with _OCR_LOCK:
        if _OCR_INSTANCE is not None:
            return _OCR_INSTANCE
        os.environ["PADDLE_PDX_CACHE_HOME"] = str(settings.paddle_cache_dir.resolve())
        os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        from paddleocr import PaddleOCR

        model_paths = {}
        if settings.offline_mode:
            cache = settings.paddle_cache_dir.resolve() / "official_models"
            for component, name in (
                ("text_detection", "PP-OCRv5_mobile_det"),
                ("text_recognition", "latin_PP-OCRv5_mobile_rec"),
                ("textline_orientation", "PP-LCNet_x1_0_textline_ori"),
            ):
                path = cache / name
                if not (path / "inference.pdiparams").is_file():
                    raise FileNotFoundError(f"Model OCR lokal belum tersedia: {path}")
                model_paths[f"{component}_model_dir"] = str(path)

        _OCR_INSTANCE = PaddleOCR(
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name="latin_PP-OCRv5_mobile_rec",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=True,
            device="cpu",
            cpu_threads=4,
            enable_mkldnn=False,
            **model_paths,
        )
        _accelerate_recognition_models(_OCR_INSTANCE, model_paths)
        return _OCR_INSTANCE


def _accelerate_recognition_models(ocr: Any, model_paths: dict[str, str]) -> bool:
    """Run text recognition and line orientation with oneDNN while detection stays on plain Paddle.

    On paddlepaddle 3.3.1 the detection model fails under oneDNN (ConvertPirAttribute2RuntimeAttribute),
    so the whole pipeline had oneDNN switched off. Recognition is where a dense scanned page spends
    its time: a 180-line KK page took 75 to 140 s without oneDNN and 11 s with it on the same CPU.
    Any failure leaves the original, slower models in place.
    """
    try:
        inner = getattr(ocr.paddlex_pipeline, "_pipeline", ocr.paddlex_pipeline)
        fast_engine = {"paddle_static": {"run_mode": "mkldnn", "cpu_threads": 8, "enable_cinn": False}}
        swaps = []
        for attr, name, key in (
            ("text_rec_model", "latin_PP-OCRv5_mobile_rec", "text_recognition_model_dir"),
            ("textline_orientation_model", "PP-LCNet_x1_0_textline_ori", "textline_orientation_model_dir"),
        ):
            current = getattr(inner, attr, None)
            if current is None:
                continue
            batch_size = int(getattr(getattr(current, "batch_sampler", None), "batch_size", 1) or 1)
            config = {"model_name": name, "batch_size": batch_size, "engine_config": fast_engine}
            if key in model_paths:
                config["model_dir"] = model_paths[key]
            model = inner.create_model(config)
            # Prove the accelerated copy actually runs before it replaces the working one
            list(model.predict([np.full((48, 240, 3), 255, np.uint8)]))
            swaps.append((attr, model))
        for attr, model in swaps:
            setattr(inner, attr, model)
        return bool(swaps)
    except Exception:  # noqa: BLE001 - acceleration is optional; the plain models keep working
        return False


# A page counts as scanned sideways when at least this share of its text boxes stand upright.
SIDEWAYS_BOX_SHARE = 0.5
SIDEWAYS_MIN_BOXES = 6


def run_paddle_ocr_on_image(bgr_image: np.ndarray, enable_preprocess: bool = True) -> tuple[list[OCRWord], PreprocessResult]:
    if enable_preprocess:
        prep = preprocess_document_image(bgr_image)
    else:
        prep = PreprocessResult(image=bgr_image)

    if enable_preprocess and _detect_sideways_share(prep.image) >= SIDEWAYS_BOX_SHARE:
        # Photocopies of KK and KTP are often fed into the scanner sideways. The line-orientation
        # model only fixes upside-down text, and not reliably, so both quarter turns are read at
        # full size and the one with more confidently read words wins. Choosing at half size was
        # tried and picked the wrong turn on a real KTP photocopy.
        best: tuple[float, list[OCRWord], np.ndarray, int] | None = None
        for degrees, code in ((90, cv2.ROTATE_90_CLOCKWISE), (270, cv2.ROTATE_90_COUNTERCLOCKWISE)):
            turned = cv2.rotate(prep.image, code)
            turned_words, _, quality = _ocr_words(turned)
            if best is None or quality > best[0]:
                best = (quality, turned_words, turned, degrees)
        assert best is not None
        _, words, prep.image, prep.rotation_deg = best
        return words, prep
    words, _, _ = _ocr_words(prep.image)
    return words, prep


def _detect_sideways_share(image: np.ndarray) -> float:
    """Share of text boxes that stand upright, from text detection alone on a small copy (about 1 s)."""
    try:
        ocr = _get_paddle_ocr()
        inner = getattr(ocr.paddlex_pipeline, "_pipeline", ocr.paddlex_pipeline)
        scale = min(1.0, 900.0 / max(image.shape[:2]))
        small = image if scale >= 1.0 else cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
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


def _ocr_words(image: np.ndarray) -> tuple[list[OCRWord], float, float]:
    """OCR one image. Returns words, the share of upright (sideways-text) boxes, and a quality score.

    The quality score is the summed confidence of lines that contain a real word, so a rotation that
    yields more confidently read text wins over one that yields a few lucky fragments.
    """
    ocr = _get_paddle_ocr()
    preds = ocr.predict(image)
    words: list[OCRWord] = []
    boxes = 0
    upright = 0
    quality = 0.0

    for res in preds:
        data = res.json.get("res", res.json) if hasattr(res, "json") and isinstance(res.json, dict) else {}
        if not data and isinstance(res, dict):
            data = res.get("res", res)
        rec_texts = data.get("rec_texts", [])
        rec_scores = data.get("rec_scores", [])
        dt_polys = data.get("rec_polys")
        if dt_polys is None:
            dt_polys = data.get("dt_polys", [])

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

            # Split multi-word OCR line boxes proportionally into word-level tokens when needed,
            # while keeping full line bbox precision for single tokens
            parts = txt.split()
            if len(parts) <= 1:
                words.append(OCRWord(text=txt, bbox=[round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)], confidence=round(score, 4)))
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


def inspect_pdf_page_or_ocr(
    file_bytes: bytes,
    page_index: int = 0,
    mime_type: str = "application/pdf",
    enable_preprocess: bool = True,
) -> PageInspectionResult:
    """Inspect a PDF page's digital text layer first; fallback to PP-OCRv5 mobile if scanned or poor quality."""
    t0 = time.perf_counter()

    if mime_type != "application/pdf" and not file_bytes.startswith(b"%PDF-"):
        arr = np.frombuffer(file_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None:
            pil_img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
            bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        words, prep = run_paddle_ocr_on_image(bgr, enable_preprocess=enable_preprocess)
        full_text = _ocr_page_text(words)
        return PageInspectionResult(
            page_num=1,
            extraction_method="paddleocr_ppocrv5",
            text_quality_score=0.0,
            words=words,
            full_text=full_text,
            rotation_deg=prep.rotation_deg,
            skew_deg=prep.skew_deg,
            perspective_corrected=prep.perspective_corrected,
            rendered_image=prep.image,
            low_resolution=prep.low_resolution,
            processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        page = doc[page_index]
        raw_words = page.get_text("words")
        quality = _score_digital_text_layer(raw_words)

        if quality >= DIGITAL_TEXT_MIN_QUALITY:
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
                processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        # Render PDF page at 200 DPI for PP-OCRv5 mobile
        pix = page.get_pixmap(dpi=200, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    finally:
        doc.close()

    words, prep = run_paddle_ocr_on_image(bgr, enable_preprocess=enable_preprocess)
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
        processing_ms=round((time.perf_counter() - t0) * 1000.0, 2),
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
