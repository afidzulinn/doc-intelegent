"""Native ONNX Runtime adapter for LlamaIndex OCRia-nano-1 (8.1M params).

Runs the locally provisioned ONNX models under `models/ocria-nano-1/` (`det.onnx`,
`router.onnx`, and `rec_{latin,cjk,rtl,world}.onnx`) directly through the existing
`onnxruntime` / `onnxruntime-gpu` installation, preserving all Python version pins.

Pre/post-processing matches the Apache-2.0 LiteParse reference implementation:
- Line detection (`det.onnx`): RGB resized to multiples of 32 (long side <= 1600,
  adaptive second pass up to 3200 for small print), normalized to [-1, 1], 4-connected
  components, shrink-ratio 0.3 quad expansion, collinear merging, column-gutter splitting.
- Script & orientation routing (`router.onnx`): height-32 grayscale crops tiled to 512 px,
  page-level width-weighted script group selection and upside-down (180 deg) detection.
- CTC line recognition (`rec_*.onnx`): height-32 grayscale crops sorted by width, batched
  in 32s and white-padded to multiples of 128 px, in-graph argmax CTC decoding with
  timestep-aligned word spans and Latin homoglyph folding.

License note: OCRia-nano-1 weights are free for research, evaluation, benchmarking, and
internal R&D, but commercial production use by organizations above USD 2M annual revenue
or funding requires a commercial license from LlamaIndex.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.ocr_gpu import CPU_PROVIDER, CUDA_PROVIDER, expose_cuda_libraries, gpu_engine_config, require_gpu
from app.ocr_openvino import INTEL_DEVICES, OpenVinoSession

GROUPS: tuple[str, ...] = ("latin", "cjk", "rtl", "world")
DET_LONG_SIDE = 1600
DET_MIN_SCORE = 0.6
DET_SHRINK = 0.3
DET_DEFAULT_THRESH = 0.55
DET_DEFAULT_MERGE = 0.6

ADAPTIVE_MIN_H = 14.0
ADAPTIVE_TARGET_H = 22.0
ADAPTIVE_MAX_SIDE = 3200
ADAPTIVE_QUANTILE = 0.25
ADAPTIVE_MIN_COVER = 0.003
ADAPTIVE_MIN_GAIN = 1.15
ADAPTIVE_MIN_TEXT_H = 6.0
ADAPTIVE_DISPLAY_RATIO = 3.0

REC_HEIGHT = 32
REC_MIN_W = 8
REC_MAX_W = 1280
REC_BUCKET_W = 128
REC_BATCH = 32

ROUTER_W = 512
ROUTER_BATCH = 64

REQUIRED_FILES: tuple[str, ...] = (
    "det.onnx",
    "router.onnx",
    "rec_latin.onnx",
    "rec_latin.charset.json",
)

_HOMO_MAP: dict[str, str] = dict(
    zip(
        "аеорсухкіјѕԁԛԝАВЕКМНОРСТХІЈЅΑΒΕΖΗΙΚΜΝΟΡΤΥΧοαν"
        "ՍսՕօոհցզաԼՏนทรอบ๐ບນຣ໐၀ဝ",
        "aeopcyxkijsdqwABEKMHOPCTXIJSABEZHIKMNOPTYXoav"
        "UuOonhgqwLSunsououusooo",
    )
)
_DIGIT_ZEROS: tuple[int, ...] = (
    0x0660, 0x06F0, 0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66, 0x0BE6,
    0x0C66, 0x0CE6, 0x0D66, 0x0DE6, 0x0E50, 0x0ED0, 0x0F20, 0x1040,
    0x1090, 0x17E0,
)


def ocria_files_present(model_dir: Path) -> bool:
    return all((model_dir / name).is_file() for name in REQUIRED_FILES)


def _create_session(model_path: Path, *, device: str, threads: int, gpu_memory_mb: int) -> Any:
    if device in INTEL_DEVICES:
        return OpenVinoSession(model_path, device=device, threads=threads)

    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, threads)
    opts.log_severity_level = 3
    if device == "gpu":
        expose_cuda_libraries()
        cfg = gpu_engine_config(gpu_memory_mb)
        return ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=cfg["providers"],
            provider_options=cfg["provider_options"],
        )
    return ort.InferenceSession(str(model_path), sess_options=opts, providers=[CPU_PROVIDER])


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=-1, keepdims=True)


def order_quad(quad: np.ndarray) -> np.ndarray:
    """Order 4 corner points as [TL, TR, BR, BL] along the text line's long axis."""
    q = np.asarray(quad, dtype=np.float32).reshape(4, 2)
    center = q.mean(axis=0)
    e1 = q[1] - q[0]
    e2 = q[2] - q[1]
    n1 = float(np.hypot(e1[0], e1[1]))
    n2 = float(np.hypot(e2[0], e2[1]))
    long_e, short_e, long_n, short_n = (e1, e2, n1, n2) if n1 >= n2 else (e2, e1, n2, n1)
    if long_n < 1.5 * short_n and abs(float(short_e[0])) > abs(float(long_e[0])):
        u = short_e.copy()
    else:
        u = long_e.copy()
    u_norm = float(np.hypot(u[0], u[1])) + 1e-6
    u = u / u_norm
    if u[0] < 0.0:
        u = -u
    v = np.array([-u[1], u[0]], dtype=np.float32)
    rel = q - center
    a = rel @ u
    b = rel @ v
    tl = int(np.argmin(a + b))
    tr = int(np.argmax(a - b))
    br = int(np.argmax(a + b))
    bl = int(np.argmin(a - b))
    return np.stack([q[tl], q[tr], q[br], q[bl]], axis=0)


def _quad_extent(q: np.ndarray) -> tuple[float, float, float, float]:
    return (
        float(np.min(q[:, 0])),
        float(np.min(q[:, 1])),
        float(np.max(q[:, 0])),
        float(np.max(q[:, 1])),
    )


def _quad_h(q: np.ndarray) -> float:
    return float(np.hypot(q[3, 0] - q[0, 0], q[3, 1] - q[0, 1]))


def _quad_len(q: np.ndarray) -> float:
    return float(np.hypot(q[1, 0] - q[0, 0], q[1, 1] - q[0, 1]))


def _sort_reading(boxes: list[np.ndarray]) -> list[np.ndarray]:
    return sorted(boxes, key=lambda q: (round(float(np.min(q[:, 1])) / 8.0), float(np.min(q[:, 0]))))


def merge_collinear(boxes: list[np.ndarray], gap: float) -> list[np.ndarray]:
    """Join horizontally adjacent text-line quads belonging to the same line."""
    n = len(boxes)
    if n < 2 or gap <= 0.0:
        return boxes
    max_tilt = 0.35
    max_perp = 0.35
    min_h_ratio = 0.6
    max_dangle = 0.07
    cos_min = 1.0 - max_dangle * max_dangle / 2.0

    centers = np.array([q.mean(axis=0) for q in boxes], dtype=np.float32)
    u_vecs = np.zeros((n, 2), dtype=np.float32)
    lengths = np.zeros(n, dtype=np.float32)
    heights = np.zeros(n, dtype=np.float32)
    for i, q in enumerate(boxes):
        d = q[1] - q[0]
        ln = max(float(np.hypot(d[0], d[1])), 1e-3)
        u_vecs[i] = d / ln
        lengths[i] = ln
        heights[i] = max(_quad_h(q), 1e-3)
    v_vecs = np.stack([-u_vecs[:, 1], u_vecs[:, 0]], axis=1)
    flat = (np.abs(u_vecs[:, 1]) <= max_tilt) & (lengths >= 0.5 * heights)

    right = [-1] * n
    left_best = [(math.inf, -1) for _ in range(n)]
    for a in range(n):
        if not flat[a]:
            continue
        best_g = math.inf
        best_b = -1
        for b in range(n):
            if a == b or not flat[b]:
                continue
            dx = float(centers[b, 0] - centers[a, 0])
            dy = float(centers[b, 1] - centers[a, 1])
            along = dx * float(u_vecs[a, 0]) + dy * float(u_vecs[a, 1])
            if along <= 0.0:
                continue
            ha, hb = float(heights[a]), float(heights[b])
            if min(ha, hb) / max(ha, hb) < min_h_ratio:
                continue
            if abs(float(u_vecs[a, 0] * u_vecs[b, 0] + u_vecs[a, 1] * u_vecs[b, 1])) < cos_min:
                continue
            hm = 0.5 * (ha + hb)
            perp = abs(dx * float(v_vecs[a, 0]) + dy * float(v_vecs[a, 1]))
            if perp > max_perp * hm:
                continue
            g = along - 0.5 * float(lengths[a] + lengths[b])
            if g <= gap * hm and g >= -0.5 * float(min(lengths[a], lengths[b])):
                if g < best_g:
                    best_g = g
                    best_b = b
                if g < left_best[b][0]:
                    left_best[b] = (g, a)
        right[a] = best_b

    nxt = [-1] * n
    has_prev = [False] * n
    for a in range(n):
        b = right[a]
        if b >= 0 and left_best[b][1] == a:
            nxt[a] = b
            has_prev[b] = True

    out: list[np.ndarray] = []
    seen = [False] * n
    for a in range(n):
        if has_prev[a] or seen[a]:
            continue
        chain = [a]
        seen[a] = True
        while True:
            nx = nxt[chain[-1]]
            if nx < 0 or seen[nx]:
                break
            chain.append(nx)
            seen[nx] = True
        if len(chain) == 1:
            out.append(boxes[a])
            continue
        pts = np.concatenate([boxes[i] for i in chain], axis=0)
        longest = max(chain, key=lambda idx: float(lengths[idx]))
        ca = pts.mean(axis=0)
        ua = u_vecs[longest]
        va = v_vecs[longest]
        rel = pts - ca
        pa = rel @ ua
        pb = rel @ va
        a0, a1 = float(pa.min()), float(pa.max())
        b0, b1 = float(pb.min()), float(pb.max())
        quad = np.array(
            [
                ca + ua * a0 + va * b0,
                ca + ua * a1 + va * b0,
                ca + ua * a1 + va * b1,
                ca + ua * a0 + va * b1,
            ],
            dtype=np.float32,
        )
        out.append(order_quad(quad))
    for i in range(n):
        if not seen[i]:
            out.append(boxes[i])
    return out


def _merge_scales(coarse: list[np.ndarray], fine: list[np.ndarray], display_h: float) -> list[np.ndarray]:
    """Combine coarse-pass display headlines with fine-pass small-print lines."""
    same_line_h = 0.6
    missed = 0.2
    blob = 0.4
    whole = 0.8

    fine_ext = [_quad_extent(q) for q in fine]
    fine_centers = [q.mean(axis=0) for q in fine]
    fine_h = [_quad_h(q) for q in fine]
    drop_fine = [False] * len(fine)
    kept: list[np.ndarray] = []

    for b in coarse:
        bh = _quad_h(b)
        if bh < display_h:
            continue
        bx0, by0, bx1, by1 = _quad_extent(b)
        area = max((bx1 - bx0) * (by1 - by0), 1.0)
        covered = 0.0
        for x0, y0, x1, y1 in fine_ext:
            ix = max(0.0, min(x1, bx1) - max(x0, bx0))
            iy = max(0.0, min(y1, by1) - max(y0, by0))
            covered += ix * iy
        if covered < missed * area:
            kept.append(b)
            continue

        within = [
            i
            for i in range(len(fine))
            if not drop_fine[i] and bx0 <= fine_centers[i][0] <= bx1 and by0 <= fine_centers[i][1] <= by1
        ]
        pieces = [i for i in within if fine_h[i] >= same_line_h * bh]
        lower = [i for i in within if fine_h[i] < same_line_h * bh]
        lower_area = sum((fine_ext[i][2] - fine_ext[i][0]) * (fine_ext[i][3] - fine_ext[i][1]) for i in lower)
        if not pieces or lower_area >= blob * area:
            continue
        span = max(fine_ext[i][2] - fine_ext[i][0] for i in pieces)
        if len(pieces) >= 2 or span < whole * (bx1 - bx0):
            kept.append(b)
            for i in pieces:
                drop_fine[i] = True

    kept.extend(f for f, drop in zip(fine, drop_fine) if not drop)
    return kept


def split_gutters(rgb: np.ndarray, boxes: list[np.ndarray]) -> list[np.ndarray]:
    """Split line boxes that bridge across clean vertical column gutters."""
    if len(boxes) < 3:
        return boxes
    gray = rgb.mean(axis=2).astype(np.uint8)
    gh, gw = gray.shape[:2]
    ext = [_quad_extent(q) for q in boxes]
    gutter_min = 0.4
    out: list[np.ndarray] = []

    for i, q in enumerate(boxes):
        x0, y0, x1, y1 = ext[i]
        h = y1 - y0
        tilt = abs(float(q[1, 1] - q[0, 1]))
        if h < 6.0 or (x1 - x0) < 4.0 * h or tilt > 0.25 * h:
            out.append(q)
            continue
        ya = max(0, min(gh, int(y0 + 0.15 * h)))
        yb = max(0, min(gh, int(math.ceil(y1 - 0.15 * h))))
        xa = max(0, int(x0))
        xb = min(gw, int(math.ceil(x1)))
        if yb <= ya or xb <= xa:
            out.append(q)
            continue
        patch = gray[ya:yb, xa:xb]
        if int(patch.max()) - int(patch.min()) < 60:
            out.append(q)
            continue
        thr_val, _ = cv2.threshold(patch, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thr = int(thr_val)

        # Suppress printed vertical rules that run solidly above and below the text line
        band = int(math.ceil(0.35 * h))
        top_i, bot_i = max(0, int(y0)), min(gh, int(math.ceil(y1)))
        above_a, above_b = max(0, top_i - band), top_i
        below_a, below_b = bot_i, min(gh, bot_i + band)
        in_col = (gray[top_i:bot_i, xa:xb] < thr).mean(axis=0) if bot_i > top_i else np.zeros(xb - xa)
        ab_col = (gray[above_a:above_b, xa:xb] < thr).mean(axis=0) if above_b > above_a else np.zeros(xb - xa)
        bl_col = (gray[below_a:below_b, xa:xb] < thr).mean(axis=0) if below_b > below_a else np.zeros(xb - xa)
        solid = (in_col >= 0.9) & (ab_col >= 0.8) & (bl_col >= 0.8)
        rule_mask = np.zeros(xb - xa, dtype=bool)
        if np.any(solid):
            max_w = max(3, int(math.ceil(0.15 * h)))
            pad = max(2, int(math.ceil(0.06 * h)))
            idx_s = 0
            n_col = len(solid)
            while idx_s < n_col:
                if not solid[idx_s]:
                    idx_s += 1
                    continue
                start = idx_s
                while idx_s < n_col and solid[idx_s]:
                    idx_s += 1
                if (idx_s - start) <= max_w:
                    lo = max(0, start - pad)
                    hi = min(n_col, idx_s + pad)
                    rule_mask[lo:hi] = True

        col_ink = np.any(patch < thr, axis=0) & (~rule_mask)
        ink_idx = np.flatnonzero(col_ink)
        if len(ink_idx) < 2:
            out.append(q)
            continue

        cy = 0.5 * (y0 + y1)
        tol = 0.6 * h
        cuts: list[tuple[float, float]] = []
        gaps = np.diff(ink_idx)
        for g_pos in np.flatnonzero(gaps > gutter_min * h):
            a = float(xa + int(ink_idx[g_pos]) + 1)
            b = float(xa + int(ink_idx[g_pos + 1]))
            if a - x0 < 3.0 * h:
                continue
            left_cnt = 0
            right_cnt = 0
            for j, e in enumerate(ext):
                if j == i:
                    continue
                eh = e[3] - e[1]
                if not (0.5 * h < eh < 2.0 * h):
                    continue
                if abs(0.5 * (e[1] + e[3]) - cy) >= 25.0 * h:
                    continue
                if abs(e[0] - b) < tol:
                    left_cnt += 1
                if abs(e[2] - a) < tol:
                    right_cnt += 1
            if left_cnt < 1 or right_cnt < 1 or (left_cnt + right_cnt) < 3:
                continue

            margin = max(1.0, (b - a) * 0.25)
            sa = max(0, int(a + margin))
            sb = min(gw, int(b - margin))
            if sb <= sa:
                continue
            ok_cnt = 0
            bad_cnt = 0
            for j, e in enumerate(ext):
                if j == i:
                    continue
                eh = e[3] - e[1]
                if not (0.5 * h < eh < 2.0 * h):
                    continue
                if abs(0.5 * (e[1] + e[3]) - cy) > 4.0 * h:
                    continue
                if e[2] <= sa or e[0] >= sb:
                    ok_cnt += 1
                    continue
                ra = max(0, min(gh, int(e[1] + 0.15 * eh)))
                rb = max(0, min(gh, int(math.ceil(e[3] - 0.15 * eh))))
                if rb > ra and np.any(gray[ra:rb, sa:sb] < thr):
                    bad_cnt += 1
                else:
                    ok_cnt += 1
            if ok_cnt >= 2 and (bad_cnt == 0 or (bad_cnt == 1 and ok_cnt >= 3)):
                cuts.append((a, b))

        if not cuts:
            out.append(q)
            continue
        pad = 0.15 * h
        edges = [x0]
        for a, b in cuts:
            edges.append(a + pad)
            edges.append(b - pad)
        edges.append(x1)
        for k in range(0, len(edges), 2):
            s_x, e_x = edges[k], edges[k + 1]
            if e_x - s_x > 0.5 * h:
                out.append(
                    np.array(
                        [[s_x, y0], [e_x, y0], [e_x, y1], [s_x, y1]],
                        dtype=np.float32,
                    )
                )
    return out


def _is_latin_letter(ch: str) -> bool:
    code = ord(ch)
    return ch.isascii() and ch.isalpha() or (ch.isalpha() and 0x00C0 <= code <= 0x024F)


def _latin_lookalike(ch: str, upper: bool) -> str | None:
    mapped = _HOMO_MAP.get(ch)
    if mapped is not None:
        return mapped
    if ch == "т":
        return "T" if upper else "t"
    if ch == "н":
        return "H" if upper else "h"
    if ch == "м":
        return "M" if upper else "m"
    if ch in ("п", "л"):
        return "n"
    if ch == "г":
        return "r"
    return None


def _fold_digit(ch: str) -> str:
    code = ord(ch)
    for zero in _DIGIT_ZEROS:
        if zero <= code <= zero + 9:
            return str(code - zero)
    return ch


def clean_latin(text: str) -> str:
    """Fold stray Cyrillic/Greek/other-script homoglyphs inside Latin words."""
    lat = sum(_is_latin_letter(c) for c in text)
    oth = sum(c.isalpha() and not _is_latin_letter(c) for c in text)
    latin_line = lat > 0 and lat >= 2 * oth
    if not latin_line and lat == 0:
        return text

    words_out: list[str] = []
    for word in text.split():
        wl = sum(_is_latin_letter(c) for c in word)
        wo = sum(c.isalpha() and not _is_latin_letter(c) for c in word)
        upper = sum(c.isupper() for c in word) > sum(c.islower() for c in word)
        all_lookalike = wo > 0 and all(
            (not c.isalpha())
            or _is_latin_letter(c)
            or (_latin_lookalike(c, upper) is not None and not (0x0370 <= ord(c) <= 0x03FF))
            for c in word
        )
        fold_word = (latin_line and (wl >= wo or all_lookalike)) or (wl > 0 and wl >= wo)
        if not fold_word:
            words_out.append(word)
            continue
        chars_out: list[str] = []
        for ch in word:
            if latin_line:
                ch = _fold_digit(ch)
            if ch.isalpha() and not _is_latin_letter(ch):
                repl = _latin_lookalike(ch, upper)
                if repl is not None and (latin_line or 0x0370 <= ord(ch) <= 0x04FF):
                    chars_out.append(repl)
                    continue
            chars_out.append(ch)
        words_out.append("".join(chars_out))
    return " ".join(words_out)


def _crop_quad(rgb: np.ndarray, quad: np.ndarray) -> np.ndarray:
    q = np.asarray(quad, dtype=np.float32)
    w = max(2, int(max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[3] - q[2]))))
    h = max(2, int(max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))))
    dst = np.array([[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]], dtype=np.float32)
    mat = cv2.getPerspectiveTransform(q, dst)
    crop = cv2.warpPerspective(rgb, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if h / float(w) >= 1.5:
        crop = np.rot90(crop, 1)
    return crop


def _prep_gray_line(crop_rgb: np.ndarray, min_w: int, max_w: int | None) -> np.ndarray:
    gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY) if crop_rgb.ndim == 3 else crop_rgb
    h, w = gray.shape[:2]
    nw = int(round(w * REC_HEIGHT / max(h, 1)))
    nw = max(min_w, nw)
    if max_w is not None:
        nw = min(max_w, nw)
    interp = cv2.INTER_AREA if h > REC_HEIGHT else cv2.INTER_LINEAR
    return cv2.resize(gray, (nw, REC_HEIGHT), interpolation=interp)


@dataclass
class _RecognizerState:
    session: Any
    chars: list[str]
    stride: int
    visual_rtl: bool


class OcriaNanoPipeline:
    """Drop-in OCR pipeline compatible with `app.ocr`'s `.predict(bgr_image)` contract."""

    def __init__(self, model_dir: Path, *, device: str = "cpu", threads: int = 4, gpu_memory_mb: int = 3072) -> None:
        self.model_dir = model_dir
        self.device = device
        self.threads = threads
        self.gpu_memory_mb = gpu_memory_mb

        if device == "gpu":
            expose_cuda_libraries()
            require_gpu(model_dir / "det.onnx")

        meta_path = model_dir / "det.meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        self.det_thresh = float(meta.get("thresh", DET_DEFAULT_THRESH))
        self.det_merge = float(meta.get("merge", DET_DEFAULT_MERGE))

        self.det_session = _create_session(
            model_dir / "det.onnx", device=device, threads=threads, gpu_memory_mb=gpu_memory_mb
        )
        self.router_session = _create_session(
            model_dir / "router.onnx", device=device, threads=threads, gpu_memory_mb=gpu_memory_mb
        )
        self._recognizers: dict[str, _RecognizerState] = {}
        # Pre-load Latin recognizer (921 KB); other script families load lazily if encountered
        self._get_recognizer("latin")

    def _get_recognizer(self, group: str) -> _RecognizerState:
        if group in self._recognizers:
            return self._recognizers[group]
        onnx_path = self.model_dir / f"rec_{group}.onnx"
        charset_path = self.model_dir / f"rec_{group}.charset.json"
        if not onnx_path.is_file() or not charset_path.is_file():
            return self._get_recognizer("latin")
        chars: list[str] = json.loads(charset_path.read_text(encoding="utf-8"))
        meta_path = self.model_dir / f"rec_{group}.meta.json"
        visual_rtl = False
        if meta_path.is_file():
            visual_rtl = bool(json.loads(meta_path.read_text(encoding="utf-8")).get("visual_rtl", False))
        session = _create_session(
            onnx_path, device=self.device, threads=self.threads, gpu_memory_mb=self.gpu_memory_mb
        )
        probe = np.ones((1, 1, REC_HEIGHT, 64), dtype=np.float32)
        (ids,) = session.run(["ids"], {"x": probe})
        steps = max(int(ids.shape[1]), 1)
        state = _RecognizerState(session=session, chars=chars, stride=max(1, 64 // steps), visual_rtl=visual_rtl)
        self._recognizers[group] = state
        return state

    def _detect_at(self, rgb: np.ndarray, long_side: int) -> tuple[list[np.ndarray], float]:
        big_h, big_w = rgb.shape[:2]
        scale = min(1.0, float(long_side) / float(max(big_h, big_w, 1)))
        h = max(32, int(round(big_h * scale / 32.0)) * 32)
        w = max(32, int(round(big_w * scale / 32.0)) * 32)
        sx = float(w) / float(max(big_w, 1))
        sy = float(h) / float(max(big_h, 1))

        small = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)
        x = (small.astype(np.float32) / 127.5 - 1.0).transpose(2, 0, 1)[None, :, :, :]
        x = np.ascontiguousarray(x, dtype=np.float32)

        (prob_out,) = self.det_session.run(["prob"], {"x": x})
        prob = prob_out[0, 0]
        ph, pw = prob.shape[:2]
        stride = float(h) / float(max(ph, 1))

        mask = (prob > self.det_thresh).astype(np.uint8)
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)

        boxes: list[np.ndarray] = []
        for lbl in range(1, num_labels):
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            if area < 2:
                continue
            cx0 = int(stats[lbl, cv2.CC_STAT_LEFT])
            cy0 = int(stats[lbl, cv2.CC_STAT_TOP])
            cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
            ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            sub_lbl = labels[cy0 : cy0 + ch, cx0 : cx0 + cw] == lbl
            mean_p = float(prob[cy0 : cy0 + ch, cx0 : cx0 + cw][sub_lbl].mean())
            if mean_p < DET_MIN_SCORE:
                continue

            ys, xs = np.nonzero(sub_lbl)
            pts_list: list[tuple[float, float]] = []
            # Per-row left/right pixel cell corners (matches LiteParse cell hull)
            row_ids = np.unique(ys)
            for ry in row_ids:
                row_xs = xs[ys == ry]
                lx = float(cx0 + int(row_xs.min())) * stride
                rx = float(cx0 + int(row_xs.max()) + 1) * stride
                ty = float(cy0 + int(ry)) * stride
                by = float(cy0 + int(ry) + 1) * stride
                pts_list.extend(((lx, ty), (lx, by), (rx, ty), (rx, by)))

            pts = np.asarray(pts_list, dtype=np.float32)
            rect = cv2.minAreaRect(pts)
            (rcx, rcy), (rw, rh), angle = rect
            box4 = cv2.boxPoints(rect)
            e0 = box4[1] - box4[0]
            e1 = box4[2] - box4[1]
            # Line height is the edge nearer vertical
            if abs(float(e0[0])) >= abs(float(e0[1])):
                kernel_h = float(np.hypot(e1[0], e1[1]))
            else:
                kernel_h = float(np.hypot(e0[0], e0[1]))
            line_h = kernel_h / (1.0 - 2.0 * DET_SHRINK)
            d = DET_SHRINK * line_h
            expanded = cv2.boxPoints(((rcx, rcy), (rw + 2.0 * d, rh + 2.0 * d), angle))
            expanded[:, 0] = np.clip(expanded[:, 0] / sx, 0.0, float(big_w))
            expanded[:, 1] = np.clip(expanded[:, 1] / sy, 0.0, float(big_h))
            boxes.append(order_quad(expanded))

        if self.det_merge > 0.0:
            boxes = merge_collinear(boxes, self.det_merge)
        boxes = _sort_reading(boxes)
        return boxes, scale

    def _adaptive_side(self, boxes: list[np.ndarray], scale: float, h_img: int, w_img: int) -> tuple[int, float] | None:
        if len(boxes) < 8:
            return None
        hs = [
            (_quad_h(q) * scale, _quad_len(q))
            for q in boxes
            if _quad_h(q) * scale >= ADAPTIVE_MIN_TEXT_H
        ]
        if not hs:
            return None
        hs.sort(key=lambda item: item[0])
        total_len = sum(item[1] for item in hs)
        acc = 0.0
        small_h = hs[-1][0]
        for hk, ln in hs:
            acc += ln
            if acc >= ADAPTIVE_QUANTILE * total_len:
                small_h = hk
                break
        if small_h >= ADAPTIVE_MIN_H:
            return None

        small_area = 0.0
        for q in boxes:
            hq = _quad_h(q) * scale
            if ADAPTIVE_MIN_TEXT_H <= hq < ADAPTIVE_MIN_H:
                x0, y0, x1, y1 = _quad_extent(q)
                small_area += (x1 - x0) * (y1 - y0)
        if small_area / float(max(h_img * w_img, 1)) < ADAPTIVE_MIN_COVER:
            return None

        raw_side = min(int(DET_LONG_SIDE * ADAPTIVE_TARGET_H / max(small_h, 1.0)), ADAPTIVE_MAX_SIDE)
        side = min((raw_side // 32) * 32, max(h_img, w_img))
        if float(side) < float(DET_LONG_SIDE) * ADAPTIVE_MIN_GAIN:
            return None
        return side, small_h / max(scale, 1e-6)

    def detect_polys(self, bgr: np.ndarray) -> list[np.ndarray]:
        """Fast first-pass line polygon detection (used by sideways-page orientation check)."""
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        boxes, _ = self._detect_at(rgb, DET_LONG_SIDE)
        return boxes

    def _detect_full(self, rgb: np.ndarray) -> list[np.ndarray]:
        boxes, scale = self._detect_at(rgb, DET_LONG_SIDE)
        adaptive = self._adaptive_side(boxes, scale, rgb.shape[0], rgb.shape[1])
        if adaptive is not None:
            side, small_h = adaptive
            fine, _ = self._detect_at(rgb, side)
            boxes = _sort_reading(_merge_scales(boxes, fine, ADAPTIVE_DISPLAY_RATIO * small_h))
        boxes = split_gutters(rgb, boxes)
        return _sort_reading(boxes)

    def _route(self, crops: list[np.ndarray]) -> tuple[list[int], bool]:
        if not crops:
            return [], False
        group_probs = np.zeros((len(crops), 4), dtype=np.float32)
        flip_probs = np.zeros(len(crops), dtype=np.float32)

        for start in range(0, len(crops), ROUTER_BATCH):
            part = crops[start : start + ROUTER_BATCH]
            batch = np.empty((len(part), 1, REC_HEIGHT, ROUTER_W), dtype=np.float32)
            for j, crop in enumerate(part):
                g = _prep_gray_line(crop, REC_MIN_W, None)
                nw = g.shape[1]
                tiled = g[:, np.arange(ROUTER_W) % nw]
                batch[j, 0] = tiled.astype(np.float32) / 127.5 - 1.0
            g_logits, f_logits = self.router_session.run(["group", "flip"], {"x": batch})
            gp = _softmax(g_logits)
            fp = _softmax(f_logits)[:, 1]
            group_probs[start : start + len(part)] = gp
            flip_probs[start : start + len(part)] = fp

        widths = np.array([float(c.shape[1]) for c in crops], dtype=np.float64)
        wsum = float(widths.sum()) or 1.0
        share = (group_probs.astype(np.float64) * widths[:, None]).sum(axis=0) / wsum
        dom = int(np.argmax(share))
        if dom != 0 and float(share[dom]) <= 0.65:
            dom = 0

        groups: list[int] = []
        for idx, crop in enumerate(crops):
            p = group_probs[idx]
            own = int(np.argmax(p))
            pmax = float(np.max(p))
            if own != dom and pmax > 0.9 and float(crop.shape[1]) >= 4.0 * float(crop.shape[0]):
                groups.append(own)
            else:
                groups.append(dom)

        flip_vote = float((flip_probs.astype(np.float64) * widths).sum())
        flip = len(crops) >= 3 and flip_vote > 0.7 * wsum
        return groups, flip

    def _recognize_group(self, group_name: str, crops: list[np.ndarray]) -> list[tuple[str, float, list[tuple[float, float]]]]:
        if not crops:
            return []
        rec = self._get_recognizer(group_name)
        lines = [_prep_gray_line(c, REC_MIN_W, REC_MAX_W) for c in crops]
        widths = [line.shape[1] for line in lines]
        order = sorted(range(len(lines)), key=lambda i: widths[i])
        results: list[tuple[str, float, list[tuple[float, float]]]] = [("", 0.0, []) for _ in lines]

        for start in range(0, len(order), REC_BATCH):
            batch_idx = order[start : start + REC_BATCH]
            max_w = max(widths[i] for i in batch_idx)
            padded_w = ((max_w + REC_BUCKET_W - 1) // REC_BUCKET_W) * REC_BUCKET_W
            batch = np.ones((len(batch_idx), 1, REC_HEIGHT, padded_w), dtype=np.float32)
            for j, i in enumerate(batch_idx):
                nw = widths[i]
                batch[j, 0, :, :nw] = lines[i].astype(np.float32) / 127.5 - 1.0

            ids_all, conf_all = rec.session.run(["ids", "conf"], {"x": batch})
            t_all = int(ids_all.shape[1])
            for j, i in enumerate(batch_idx):
                nw = widths[i]
                t_valid = min(nw // rec.stride, t_all)
                ids = ids_all[j, :t_valid]
                confs = conf_all[j, :t_valid]
                text_parts: list[str] = []
                char_confs: list[float] = []
                spans: list[list[int]] = []
                in_word = False
                prev = 0
                for k in range(t_valid):
                    c = int(ids[k])
                    if c != 0 and c != prev:
                        ch_idx = c - 1
                        if 0 <= ch_idx < len(rec.chars):
                            tok = rec.chars[ch_idx]
                            text_parts.append(tok)
                            if not tok.strip():
                                in_word = False
                            elif in_word:
                                spans[-1][1] = k
                            else:
                                spans.append([k, k])
                                in_word = True
                        char_confs.append(float(confs[k]))
                    prev = c

                raw_text = "".join(text_parts)
                word_spans: list[tuple[float, float]] = []
                if not rec.visual_rtl:
                    wl = float(max(nw, 1))
                    px = float(rec.stride)
                    for a, b in spans:
                        x0 = max(0.0, float(a) * px - px) / wl
                        x1 = min(wl, float(b + 1) * px + px) / wl
                        word_spans.append((x0, x1))
                text = clean_latin(raw_text) if group_name == "latin" else raw_text
                mean_conf = float(sum(char_confs) / len(char_confs)) if char_confs else 0.0
                results[i] = (text, mean_conf, word_spans)

        return results

    def predict(self, bgr_image: np.ndarray) -> list[dict[str, Any]]:
        """Run detection, routing, and CTC recognition on one BGR page image."""
        if bgr_image is None or bgr_image.size == 0:
            return [{"res": {"rec_texts": [], "rec_scores": [], "rec_polys": [], "rec_word_spans": []}}]

        rgb = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2RGB)
        boxes = self._detect_full(rgb)
        if not boxes:
            return [{"res": {"rec_texts": [], "rec_scores": [], "rec_polys": [], "rec_word_spans": []}}]

        crops = [_crop_quad(rgb, q) for q in boxes]
        groups, flip = self._route(crops)
        if flip:
            crops = [np.rot90(c, 2) for c in crops]

        per_group: dict[int, list[int]] = {}
        for idx, g_idx in enumerate(groups):
            per_group.setdefault(g_idx, []).append(idx)

        rec_texts: list[str] = [""] * len(boxes)
        rec_scores: list[float] = [0.0] * len(boxes)
        rec_word_spans: list[list[tuple[float, float]]] = [[] for _ in boxes]

        for g_idx, indices in per_group.items():
            group_name = GROUPS[g_idx]
            group_crops = [crops[i] for i in indices]
            reads = self._recognize_group(group_name, group_crops)
            for idx, (txt, conf, spans) in zip(indices, reads):
                rec_texts[idx] = txt
                rec_scores[idx] = conf
                rec_word_spans[idx] = spans

        return [
            {
                "res": {
                    "rec_texts": rec_texts,
                    "rec_scores": rec_scores,
                    "rec_polys": boxes,
                    "rec_word_spans": rec_word_spans,
                }
            }
        ]
