"""Synthetic, in-memory PDF fixtures. No OCR weights or external services required."""
import fitz
import numpy as np
import pytest

from app import ocr
from app.config import settings
from app.workflow.agents import Reading, validate
from app.workflow.policy import Rule


def pdf_bytes(*, marks=True, rotation=0):
    with fitz.open() as pdf:
        page = pdf.new_page(width=450, height=600)
        page.insert_text((35, 50), "Header untuk dokumen pengiriman pada hari ini", fontsize=13)
        with fitz.open() as image:
            area = image.new_page(width=370, height=340)
            area.draw_rect(area.rect, color=None, fill=(0.91, 0.91, 0.91))
            if marks:
                area.insert_text((28, 60), "Departemen: Operasi", fontsize=17)
                area.insert_text((28, 100), "Dokumen uji pemeriksaan pengiriman", fontsize=16)
            raster = area.get_pixmap(dpi=140).tobytes("png")
        page.insert_image(fitz.Rect(40, 120, 410, 460), stream=raster)
        page.set_rotation(rotation)
        return pdf.tobytes()


@pytest.mark.parametrize("rotation", [0, 90])
def test_header_and_embedded_scan_are_merged_with_one_coordinate_system(monkeypatch, rotation):
    monkeypatch.setattr(settings, "workflow_enabled", True)
    def recognize(img, **kwargs):
        assert img.dtype == np.uint8 and img.shape[2] == 3
        header = [100, 105, 190, 148] if rotation == 0 else [1520, 100, 1590, 190]
        extra = [190, 450, 490, 510] if rotation == 0 else [1150, 190, 1210, 490]
        return [ocr.OCRWord("Header", header), ocr.OCRWord("Departemen: Operasi", extra)], ocr.PreprocessResult(img)
    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", recognize)
    page = ocr.inspect_pdf_page_or_ocr(pdf_bytes(rotation=rotation))
    assert "hybrid_pdf" in page.applied_preprocess
    assert page.full_text.count("Header") == 1 and page.full_text.count("Departemen") == 1
    assert len(page.words) == 8
    assert all(0 <= w.bbox[0] < w.bbox[2] <= page.page_size[0] and
               0 <= w.bbox[1] < w.bbox[3] <= page.page_size[1] for w in page.words)


def test_legacy_reader_and_flat_background_skip_ocr(monkeypatch):
    def unexpected(*a, **kw):
        raise AssertionError("raster path not expected")
    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", unexpected)
    monkeypatch.setattr(settings, "workflow_enabled", False)
    assert ocr.inspect_pdf_page_or_ocr(pdf_bytes()).extraction_method == "digital_text"
    monkeypatch.setattr(settings, "workflow_enabled", True)
    assert ocr.inspect_pdf_page_or_ocr(pdf_bytes(marks=False)).extraction_method == "digital_text"


def test_missing_ocr_model_retains_native_text_and_blocks_release(monkeypatch):
    from types import SimpleNamespace
    from app.workflow.agents import extract_layout

    def missing(*a, **kw):
        raise FileNotFoundError
    monkeypatch.setattr(settings, "workflow_enabled", True)
    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", missing)
    page = ocr.inspect_pdf_page_or_ocr(pdf_bytes(), enable_preprocess=False)
    assert len(page.words) == 7
    doc = SimpleNamespace(page_types={1: "dokumen_umum"}, fields={}, status="ready")
    reading = extract_layout([page], doc)
    assert reading.pages[0]["lane"] == "hybrid"
    assert reading.pages[0]["engine"] is None
    assert set(validate(doc, reading, Rule())) == {"unread_image", "ocr_unavailable"}
    assert validate(doc, Reading([dict(reading.pages[0], unread_image=False, ocr_unavailable=False)],
                                 total_words=7), Rule()) == ["hybrid_check"]
