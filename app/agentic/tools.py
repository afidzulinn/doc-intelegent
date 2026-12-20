"""Only local, read-only tools. A timeout discards the result, never publishes a late answer."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from threading import BoundedSemaphore
from typing import Callable

import cv2
import psutil

from app.agentic.contracts import ActionPlan, Capability, Code
from app.agentic.field_retry import FIELDS_BY_TYPE, needs_retry
from app.agentic.observation import Workspace, valid_box
from app.config import Settings
from app.extractors import extract_ktp_fields
from app.ocr import PageInspectionResult, run_paddle_ocr_on_image
from app.ocr_engines import active_engine, is_installed, model_path
from app.ocr_fast import load_rec_config
from app.ocr_gpu import gpu_runtime_available
from app.ocr_runtime import choose_backend, onnx_available
from app.region_reading import read_image_part
from app.vlm_adapter import PaddleOcrVlClient, resolve_vlm_artifacts

# Single outstanding recovery per worker process, including abandoned native calls.
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="docintel-region")
_SLOT = BoundedSemaphore(1)


@dataclass(frozen=True, repr=False)
class Reading:
    text: str
    score: float | None = None


Reader = Callable[[ActionPlan, PageInspectionResult, list[float], float], Reading]


@lru_cache(maxsize=16)
def _digit_dictionary(recognition: str, revision: int) -> bool:
    return set("0123456789") <= set(load_rec_config(model_path(recognition)).charset)


def capabilities(config: Settings) -> tuple[Capability, ...]:
    engine = active_engine()
    charset = model_path(engine.recognition) / "inference.yml"
    reason: Code | None = None
    if engine.kind != "paddle" or config.ocr_engine != engine.key:
        reason = "incompatible"
    else:
        try:
            backend = choose_backend(engine)
            if not (onnx_available(engine) if backend == "onnxruntime" else is_installed(engine)):
                reason = "model_missing"
            elif config.ocr_device == "gpu" and (backend != "onnxruntime" or not gpu_runtime_available()):
                reason = "incompatible"
            elif not _digit_dictionary(engine.recognition, charset.stat().st_mtime_ns):
                reason = "unsupported_charset"
        except (OSError, ValueError):
            reason = "model_missing"
    device = "gpu" if config.ocr_device == "gpu" else "cpu"
    targets = ("nik", *(name for group in FIELDS_BY_TYPE.values() for name in group))
    result = [Capability(action=action, engine=engine.key, available=reason is None, reason=reason, device=device,
                         targets=targets if action.startswith("region") else ("nik",))
              for action in ("region_pad", "region_contrast", "page_alternative")]
    vlm_reason = "disabled"
    if config.agent_local_vlm_enabled and config.agent_local_vlm_port:
        vlm_reason = None if resolve_vlm_artifacts().installed else "model_missing"
    result.append(Capability(action="local_visual", engine="paddleocr_vl_1_6", device="loopback", targets=("nik",),
                             available=vlm_reason is None, reason=vlm_reason))
    return tuple(result)


def region_ratio(page: PageInspectionResult, box: list[float] | None) -> float | None:
    if not box or not page.page_size or not valid_box(page, box):
        return None
    width, height = page.page_size
    x1, y1, x2, y2 = box
    return (x2-x1)*(y2-y1) / (width*height)


def precondition(work: Workspace, cap: Capability, config: Settings, name: str = "nik") -> Code | None:
    field = work.get(name)
    if not field or name not in cap.targets:
        return "incompatible"
    kind = work.document.page_types.get(field.page_num)
    if name == "nik" and kind != "ktp":
        return "incompatible"
    if name != "nik" and (
        name not in FIELDS_BY_TYPE.get(kind, ()) or kind != work.document.classification.doc_type
        or cap.action not in ("region_pad", "region_contrast") or not needs_retry(field)
    ):
        return "incompatible"
    page = work.pages.get(field.page_num)
    if not page or not field.bbox or not (area := region_ratio(page, field.bbox)):
        return "no_region"
    if page.extraction_method == "digital_text":
        return "digital_page"
    if page.rendered_image is None:
        return "missing_image"
    if page.page_size != (page.rendered_image.shape[1], page.rendered_image.shape[0]):
        return "no_region"
    # AgenticOCR penalizes regions over 85%. Here they are ineligible for a field retry.
    # Refuse a full-page fallback as well when the only anchor is this unreliable.
    x1, y1, x2, y2 = map(round, field.bbox)
    if area > .85 or (x2-x1)*(y2-y1) > 2_000_000:
        return "oversized_region"
    if min(x2-x1, y2-y1) < 8:
        return "small_region"
    if not cap.available:
        return cap.reason or "disabled"
    if cap.languages:
        language = next((p.language for p in work.observations if p.page == field.page_num), "unknown")
        if language not in cap.languages:
            return "language_unknown" if language == "unknown" else "incompatible"
    if cap.action == "local_visual" and not (config.agent_local_vlm_enabled and config.agent_local_vlm_port):
        return "disabled"
    if psutil.Process().memory_info().rss >= config.worker_max_memory_mb * 1024**2:
        return "memory_limit"
    return None


def _overlap(a: list[float], b: list[float]) -> bool:
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return area > 0 and 2 * area >= max((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))


def local_reader(config: Settings) -> Reader:
    def read(plan: ActionPlan, page: PageInspectionResult, box: list[float], timeout: float) -> Reading:
        image = page.rendered_image
        if image is None:
            raise ValueError("missing_image")
        if plan.action == "page_alternative":
            # One pass only, no nested KTP retries, no cross-page substitution.
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            words, _ = run_paddle_ocr_on_image(cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR), enable_preprocess=False)
            fields = extract_ktp_fields(words, page_num=plan.page, enable_crop_reocr=False)
            for item in fields:
                if item.field_name == "nik" and item.bbox and _overlap(box, item.bbox):
                    return Reading(item.field_value or "", item.confidence)
            return Reading("")
        x1, y1, x2, y2 = map(round, box)
        crop = image[y1:y2, x1:x2]
        if not crop.size:
            return Reading("")
        if plan.action == "local_visual":
            if not config.agent_local_vlm_enabled or not config.agent_local_vlm_port:
                raise ValueError("disabled")
            client = PaddleOcrVlClient(f"http://127.0.0.1:{config.agent_local_vlm_port}")
            output = client.read_page(crop, max_tokens=48, timeout=timeout, local_only=True)
            return Reading("" if output.looped or output.cut_off else output.text)
        if plan.action == "region_contrast":
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            crop = cv2.cvtColor(cv2.equalizeHist(gray), cv2.COLOR_GRAY2BGR)
        raw, score = read_image_part(crop, [0, 0, crop.shape[1], crop.shape[0]])
        return Reading(raw, score)
    return read


def bounded_read(reader: Reader, plan: ActionPlan, page: PageInspectionResult, box: list[float], timeout: float) -> Reading:
    if timeout <= 0 or not _SLOT.acquire(blocking=False):
        raise TimeoutError
    try:
        future = _POOL.submit(reader, plan, page, list(box), timeout)
    except BaseException:
        _SLOT.release()
        raise
    future.add_done_callback(lambda _: _SLOT.release())
    return future.result(timeout=timeout)
