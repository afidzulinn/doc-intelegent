"""The OCR engines this installation can use, and which one is active.

One place names every engine: its detection and recognition models and whether the recognition
model may run under oneDNN. `app.ocr` loads whatever is active here; the model catalog and the
launcher list the same entries. The active engine is fixed for the life of the process (the models
stay loaded), so changing it means a restart, which the launcher does from the sign-in page.

Model folders live in `models/paddleocr/official_models/<model name>/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config import settings

LINE_ORIENTATION_MODEL = "PP-LCNet_x1_0_textline_ori"


@dataclass(frozen=True)
class OcrEngine:
    key: str
    label: str
    note: str
    detection: str
    recognition: str
    kind: str = "paddle"  # "paddle" | "ocria_nano" | "indra"

    @property
    def models(self) -> tuple[str, ...]:
        if self.kind == "indra":
            return (self.detection, "order.onnx", self.recognition)
        if self.kind == "ocria_nano":
            return (self.detection, "router.onnx", self.recognition)
        return (self.detection, self.recognition, LINE_ORIENTATION_MODEL)


ENGINES: dict[str, OcrEngine] = {
    engine.key: engine
    for engine in (
        OcrEngine(
            "ppocrv5_mobile",
            "PP-OCRv5 mobile",
            "Pembaca huruf Latin yang ringan. Bawaan sejak awal.",
            "PP-OCRv5_mobile_det",
            "latin_PP-OCRv5_mobile_rec",
        ),
        OcrEngine(
            "ppocrv6_small",
            "PP-OCRv6 small",
            "Generasi terbaru, satu model untuk 50 bahasa. Ukuran menengah.",
            "PP-OCRv6_small_det",
            "PP-OCRv6_small_rec",
        ),
        OcrEngine(
            "ppocrv6_medium",
            "PP-OCRv6 medium",
            "Generasi terbaru, paling teliti dan paling berat.",
            "PP-OCRv6_medium_det",
            "PP-OCRv6_medium_rec",
        ),
        OcrEngine(
            "ocria_nano",
            "OCRia-nano-1",
            "LlamaIndex 8,1M param (ONNX, ringan di CPU). Gratis untuk riset/benchmark; produksi komersial > USD 2 juta butuh lisensi.",
            "det.onnx",
            "rec_latin.onnx",
            kind="ocria_nano",
        ),
        OcrEngine(
            "indra",
            "Indra OCR 1.2.0",
            "Datalab, pipeline ONNX khusus prosesor. Berjalan di .venv-indra tersendiri (app/ocr_indra.py).",
            "det.onnx",
            "rec.onnx",
            kind="indra",
        ),
    )
}
DEFAULT_ENGINE = "ppocrv5_mobile"


def models_dir() -> Path:
    return settings.paddle_cache_dir.resolve() / "official_models"


def ocria_nano_dir() -> Path:
    return settings.paddle_cache_dir.resolve().parent / "ocria-nano-1"


def model_path(name: str) -> Path:
    return models_dir() / name


def is_installed(engine: OcrEngine) -> bool:
    if engine.kind == "indra":
        from app.ocr_indra import indra_installed

        return indra_installed()
    if engine.kind == "ocria_nano":
        from app.ocria_nano import ocria_files_present

        return ocria_files_present(ocria_nano_dir())
    return all((model_path(name) / "inference.pdiparams").is_file() for name in engine.models)


def installed_engines() -> list[OcrEngine]:
    return [engine for engine in ENGINES.values() if is_installed(engine)]


def active_engine() -> OcrEngine:
    """The engine chosen in settings. An unknown key is a configuration error, not a silent fallback."""
    try:
        return ENGINES[settings.ocr_engine]
    except KeyError:
        raise ValueError(f"Mesin OCR tidak dikenal: {settings.ocr_engine}. Pilihan: {', '.join(ENGINES)}") from None
