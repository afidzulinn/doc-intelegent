"""Quantitative per-page image quality metrics, well-posed geometric validation, and coordinate tracking.

Applies classical computer vision and mathematical optimization principles:
- Adaptive quality gating: clean high-contrast scans skip unnecessary CLAHE and sharpening,
  avoiding paper-texture noise amplification while cutting per-page preprocessing latency.
- Well-posed homography checks: enforces contour convexity, interior corner angle bounds,
  and finite projective matrix conditioning before warping perspective.
- Robust deskew angle estimation: length-weighted Huber IRLS around the weighted median
  with explicit inlier support gating, preventing single noisy borders from tilting pages.
- Exact 3x3 homogeneous transform tracking: composes scale, perspective, deskew, and
  quarter-turn rotations so OCR bounding boxes can always be mapped back to original scan pixels.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Sequence

import cv2
import numpy as np

LOW_RESOLUTION_MIN_SIDE = 320
GEOMETRY_PROXY_MAX_SIDE = 900
SCALE_FLOOR_MIN_SIDE = 600
SCALE_FLOOR_TARGET_SIDE = 620
SCALE_FLOOR_MAX_LONG = 1050
SCALE_FLOOR_MAX_FACTOR = 2.5
CLAHE_ILLUM_STD_THRESHOLD = 28.0
CLAHE_LOW_CONTRAST_THRESHOLD = 110.0
CLAHE_GLARE_RATIO_THRESHOLD = 0.12
SHARPEN_BLUR_THRESHOLD = 220.0
BLANK_INK_RATIO_THRESHOLD = 0.002
BLANK_CONTRAST_THRESHOLD = 25.0

HOMOGRAPHY_MIN_ANGLE_DEG = 55.0
HOMOGRAPHY_MAX_ANGLE_DEG = 125.0
HOMOGRAPHY_MAX_COND = 1e4
HOMOGRAPHY_MAX_ASPECT_DISTORT = 2.5

DESKEW_MIN_DEG = 0.35
DESKEW_MAX_DEG = 20.0
DESKEW_MIN_SEGMENTS = 3
DESKEW_MIN_INLIER_RATIO = 0.45
DESKEW_HUBER_DELTA_DEG = 1.5


@dataclass(frozen=True)
class PageQualityMetrics:
    width: int
    height: int
    low_resolution: bool
    blur_laplacian: float
    contrast_p95_p05: float
    illumination_std: float
    glare_ratio: float
    ink_ratio: float
    is_blank: bool
    needs_clahe: bool
    needs_sharpen: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def identity_transform() -> np.ndarray:
    return np.eye(3, dtype=np.float64)


def scale_transform(sx: float, sy: float) -> np.ndarray:
    return np.array([[sx, 0.0, 0.0], [0.0, sy, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def affine_to_homography(mat_2x3: np.ndarray) -> np.ndarray:
    out = np.eye(3, dtype=np.float64)
    out[:2, :] = np.asarray(mat_2x3, dtype=np.float64)
    return out


def quarter_turn_transform(width: int, height: int, degrees_cw: int) -> np.ndarray:
    """Exact 3x3 pixel transform matching cv2.rotate for 90 CW or 270 CW (90 CCW)."""
    if degrees_cw == 90:
        # (x', y') = (height - 1 - y, x)
        return np.array([[0.0, -1.0, float(height - 1)], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    if degrees_cw == 270:
        # (x', y') = (y, width - 1 - x)
        return np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, float(width - 1)], [0.0, 0.0, 1.0]], dtype=np.float64)
    if degrees_cw == 180:
        return np.array(
            [[-1.0, 0.0, float(width - 1)], [0.0, -1.0, float(height - 1)], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
    return identity_transform()


def map_bbox_with_homography(
    bbox: list[float],
    matrix_3x3: np.ndarray | list[list[float]],
    bounds: tuple[float, float] | None = None,
) -> list[float]:
    """Project an axis-aligned [x1, y1, x2, y2] bbox through a 3x3 projective matrix."""
    x1, y1, x2, y2 = [float(v) for v in bbox]
    corners = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.float64)
    homog = np.hstack([corners, np.ones((4, 1), dtype=np.float64)])
    mat = np.asarray(matrix_3x3, dtype=np.float64).reshape(3, 3)
    proj = (mat @ homog.T).T
    w = np.where(np.abs(proj[:, 2:3]) < 1e-9, 1e-9, proj[:, 2:3])
    pts = proj[:, :2] / w
    ox1, oy1 = float(pts[:, 0].min()), float(pts[:, 1].min())
    ox2, oy2 = float(pts[:, 0].max()), float(pts[:, 1].max())
    if bounds is not None:
        bw, bh = float(bounds[0]), float(bounds[1])
        ox1 = max(0.0, min(bw, ox1))
        ox2 = max(0.0, min(bw, ox2))
        oy1 = max(0.0, min(bh, oy1))
        oy2 = max(0.0, min(bh, oy2))
    return [round(ox1, 1), round(oy1, 1), round(ox2, 1), round(oy2, 1)]


def fast_u8_percentiles(gray: np.ndarray, percentiles: Sequence[float]) -> list[float]:
    """Exact O(256) quantiles on a uint8 grayscale image via OpenCV histogram CDF."""
    hist = cv2.calcHist([gray], [0], None, [256], [0, 256]).ravel()
    cdf = np.cumsum(hist)
    total = float(cdf[-1])
    if total <= 0.0:
        return [0.0 for _ in percentiles]
    return [float(min(255, int(np.searchsorted(cdf, (float(q) / 100.0) * total)))) for q in percentiles]


def measure_page_quality(bgr_image: np.ndarray, *, gray: np.ndarray | None = None) -> PageQualityMetrics:
    """Measure blur, contrast, illumination uniformity, glare, and ink coverage on a BGR page."""
    h, w = bgr_image.shape[:2]
    gray_img = gray if gray is not None else cv2.cvtColor(bgr_image, cv2.COLOR_BGR2GRAY)

    # Downsample large pages for fast, scale-consistent global statistics
    long_side = max(h, w, 1)
    if long_side > 1200:
        scale = 1200.0 / float(long_side)
        sample = cv2.resize(gray_img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    else:
        sample = gray_img

    blur_var = float(cv2.Laplacian(sample, cv2.CV_64F).var())
    # Sparse documents (letters, certificates) often have only 1-3% ink pixels,
    # so use p01..p99 (and p00.5 fallback) rather than p05..p95 to measure true text contrast.
    p005, p01, p99 = fast_u8_percentiles(sample, (0.5, 1.0, 99.0))
    contrast = float(max(p99 - p01, p99 - p005))

    # Spatial illumination unevenness across an 8x8 background grid (using local high-percentile paper level)
    grid = cv2.resize(sample, (8, 8), interpolation=cv2.INTER_AREA)
    illum_std = float(np.std(grid))

    # Specular highlight / washed glare fraction
    glare_ratio = float(np.mean(sample >= 248))

    # Foreground ink coverage using Otsu threshold (only meaningful when contrast exists)
    if contrast < 10.0:
        ink_ratio = 0.0
    else:
        otsu_thr, _ = cv2.threshold(sample, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # Ensure we measure dark strokes on light paper (or minority polarity)
        dark_share = float(np.mean(sample < min(float(otsu_thr), float(p99) - 15.0)))
        ink_ratio = min(dark_share, 1.0 - dark_share) if dark_share > 0.65 else dark_share

    is_blank = ink_ratio < BLANK_INK_RATIO_THRESHOLD and contrast < BLANK_CONTRAST_THRESHOLD
    # Clean scans with high contrast and even background skip CLAHE; uneven/glared/faded scans get it
    needs_clahe = (not is_blank) and (
        illum_std > CLAHE_ILLUM_STD_THRESHOLD
        or contrast < CLAHE_LOW_CONTRAST_THRESHOLD
        or (glare_ratio > CLAHE_GLARE_RATIO_THRESHOLD and illum_std > 18.0)
    )
    needs_sharpen = (not is_blank) and (blur_var < SHARPEN_BLUR_THRESHOLD)

    return PageQualityMetrics(
        width=w,
        height=h,
        low_resolution=min(h, w) < LOW_RESOLUTION_MIN_SIDE,
        blur_laplacian=round(blur_var, 2),
        contrast_p95_p05=round(contrast, 2),
        illumination_std=round(illum_std, 2),
        glare_ratio=round(glare_ratio, 4),
        ink_ratio=round(ink_ratio, 4),
        is_blank=is_blank,
        needs_clahe=needs_clahe,
        needs_sharpen=needs_sharpen,
    )


def validate_quad_homography(
    src_quad: np.ndarray,
    dst_quad: np.ndarray,
    matrix: np.ndarray,
) -> bool:
    """Check convexity, interior corner angles, aspect distortion, and matrix conditioning."""
    q = np.asarray(src_quad, dtype=np.float32).reshape(4, 2)
    if not cv2.isContourConvex(q.reshape(4, 1, 2)):
        return False

    # Check interior corner angles to reject severely skewed / folded quads
    for i in range(4):
        prev_v = q[(i - 1) % 4] - q[i]
        next_v = q[(i + 1) % 4] - q[i]
        denom = float(np.linalg.norm(prev_v) * np.linalg.norm(next_v))
        if denom < 1e-6:
            return False
        cos_ang = float(np.clip(np.dot(prev_v, next_v) / denom, -1.0, 1.0))
        deg = math.degrees(math.acos(cos_ang))
        if not (HOMOGRAPHY_MIN_ANGLE_DEG <= deg <= HOMOGRAPHY_MAX_ANGLE_DEG):
            return False

    # Compare opposite edge lengths to reject extreme trapezoid collapse
    top_w = float(np.linalg.norm(q[1] - q[0]))
    bot_w = float(np.linalg.norm(q[2] - q[3]))
    left_h = float(np.linalg.norm(q[3] - q[0]))
    right_h = float(np.linalg.norm(q[2] - q[1]))
    if min(top_w, bot_w, left_h, right_h) < 40.0:
        return False
    if max(top_w, bot_w) / min(top_w, bot_w) > HOMOGRAPHY_MAX_ASPECT_DISTORT:
        return False
    if max(left_h, right_h) / min(left_h, right_h) > HOMOGRAPHY_MAX_ASPECT_DISTORT:
        return False

    mat = np.asarray(matrix, dtype=np.float64)
    if not np.all(np.isfinite(mat)):
        return False
    det_2x2 = float(mat[0, 0] * mat[1, 1] - mat[0, 1] * mat[1, 0])
    if det_2x2 <= 0.05:
        return False
    try:
        # Normalize translation scale before measuring projective conditioning
        norm_scale = max(float(np.max(dst_quad)), 1.0)
        s = np.diag([norm_scale, norm_scale, 1.0])
        s_inv = np.diag([1.0 / norm_scale, 1.0 / norm_scale, 1.0])
        cond = float(np.linalg.cond(s_inv @ mat @ s))
    except np.linalg.LinAlgError:
        return False
    return cond < HOMOGRAPHY_MAX_COND


def estimate_skew_irls(
    angles_deg: list[float],
    lengths: list[float],
    *,
    huber_delta: float = DESKEW_HUBER_DELTA_DEG,
    iterations: int = 6,
) -> tuple[float, float]:
    """Robust length-weighted Huber IRLS skew angle estimator.

    Returns (angle_deg, inlier_ratio). When fewer than DESKEW_MIN_SEGMENTS lines exist,
    returns (0.0, 0.0).
    """
    if len(angles_deg) < DESKEW_MIN_SEGMENTS:
        return 0.0, 0.0
    ang = np.asarray(angles_deg, dtype=np.float64)
    w_len = np.maximum(np.asarray(lengths, dtype=np.float64), 1.0)

    # Weighted median initialization
    order = np.argsort(ang)
    ang_s = ang[order]
    cum_w = np.cumsum(w_len[order])
    idx_med = int(np.searchsorted(cum_w, 0.5 * cum_w[-1]))
    theta = float(ang_s[min(idx_med, len(ang_s) - 1)])

    # Huber IRLS refinement
    for _ in range(iterations):
        resid = np.abs(ang - theta)
        huber_w = np.where(resid <= huber_delta, 1.0, huber_delta / np.maximum(resid, 1e-6))
        weights = w_len * huber_w
        w_sum = float(np.sum(weights))
        if w_sum <= 1e-9:
            break
        theta = float(np.sum(weights * ang) / w_sum)

    inlier_w = float(np.sum(w_len[np.abs(ang - theta) <= 2.0 * huber_delta]))
    inlier_ratio = inlier_w / float(np.sum(w_len))
    return theta, round(inlier_ratio, 4)
