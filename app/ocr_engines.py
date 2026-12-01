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

    @property
    def models(self) -> tuple[str, str, str]:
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
    )
}
DEFAULT_ENGINE = "ppocrv5_mobile"


def models_dir() -> Path:
    return settings.paddle_cache_dir.resolve() / "official_models"


def model_path(name: str) -> Path:
    return models_dir() / name


def is_installed(engine: OcrEngine) -> bool:
    return all((model_path(name) / "inference.pdiparams").is_file() for name in engine.models)


def installed_engines() -> list[OcrEngine]:
    return [engine for engine in ENGINES.values() if is_installed(engine)]


def active_engine() -> OcrEngine:
    """The engine chosen in settings. An unknown key is a configuration error, not a silent fallback."""
    try:
        return ENGINES[settings.ocr_engine]
    except KeyError:
        raise ValueError(f"Mesin OCR tidak dikenal: {settings.ocr_engine}. Pilihan: {', '.join(ENGINES)}") from None
