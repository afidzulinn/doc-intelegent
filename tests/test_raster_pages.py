"""Synthetic image frames only. No OCR model, disk images or external services."""

import io

import numpy as np
import pytest
from PIL import Image

from app import ocr
from app.raster_pages import RasterError, inspect_raster, read_rgb_page
from app.security import ValidationError, validate_upload_payload


def _pack(*frames: Image.Image, kind: str = "TIFF") -> bytes:
    with io.BytesIO() as buf:
        frames[0].save(buf, format=kind, save_all=len(frames) > 1, append_images=frames[1:], lossless=True)
        return buf.getvalue()


def test_tiff_uses_the_selected_frame_for_reading_and_evidence(monkeypatch):
    first = Image.new("RGB", (96, 64), "red")
    second = Image.new("RGB", (80, 120), "blue")
    data = _pack(first, second, Image.new("L", (100, 110), 90))
    meta = validate_upload_payload("misleading.png", data)
    assert (meta.mime_type, meta.page_count) == ("image/tiff", 3)
    monkeypatch.setattr(ocr, "preprocess_document_image", lambda img: ocr.PreprocessResult(img))
    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", lambda img, **_: ([], ocr.PreprocessResult(img)))
    for index, (shape, bgr) in enumerate([
        ((64, 96, 3), [0, 0, 255]),
        ((120, 80, 3), [255, 0, 0]),
        ((110, 100, 3), [90, 90, 90]),
    ]):
        page = ocr.inspect_pdf_page_or_ocr(data, index, meta.mime_type)
        assert page.page_num == index + 1
        assert page.rendered_image.shape == shape and page.rendered_image.dtype == np.uint8
        assert page.rendered_image[0, 0].tolist() == bgr
        rebuilt = ocr.render_reading_image(data, index, meta.mime_type)
        assert np.array_equal(page.rendered_image, rebuilt)
    for bad_index in (-1, 3):
        with pytest.raises(IndexError):
            read_rgb_page(data, bad_index)


def test_tiff_has_per_page_and_aggregate_bounds():
    page = Image.new("L", (100, 120))
    oversized = Image.new("L", (130, 190))
    with pytest.raises(ValidationError, match="halaman 2"):
        validate_upload_payload("scan.tiff", _pack(page, oversized), max_dim=150)
    with pytest.raises(ValidationError, match="TIFF"):
        validate_upload_payload("scan.tiff", _pack(page, page, page), max_pages=2)
    assert validate_upload_payload("scan.tiff", _pack(page, page), max_pages=2).page_count == 2
    big = Image.new("L", (512, 512))
    with pytest.raises(RasterError, match="memori"):
        inspect_raster(_pack(big, big), max_dim=512, max_pages=2, max_memory_mb=1)


@pytest.mark.parametrize("kind", ["WEBP", "PNG"])
def test_animation_is_not_silently_reduced_to_the_first_frame(kind):
    data = _pack(Image.new("RGB", (70, 80), "red"), Image.new("RGB", (70, 80), "blue"), kind=kind)
    with pytest.raises(ValidationError, match="animasi"):
        validate_upload_payload("picture", data)


@pytest.mark.parametrize("kind", ["TIFF", "PNG"])
def test_16_bit_scans_keep_grayscale_midtones_in_ocr_and_preview(kind):
    values = np.tile(np.array([0, 32768, 65535], dtype=np.uint16), (16, 8))
    raw = _pack(Image.fromarray(values), kind=kind)
    with read_rgb_page(raw, 0) as preview:
        assert np.asarray(preview)[0, :3, 0].tolist() == [0, 128, 255]
    assert ocr._decode_image(raw)[0, :3, 0].tolist() == [0, 128, 255]


@pytest.mark.parametrize("kind", ["WEBP", "PNG", "TIFF"])
def test_transparent_background_is_white_in_ocr_and_preview(kind):
    data = _pack(Image.new("RGBA", (70, 80), (0, 0, 0, 0)), kind=kind)
    meta = validate_upload_payload("scan.webp", data)
    assert (meta.mime_type, meta.page_count) == ("image/" + kind.lower(), 1)
    assert np.all(ocr._decode_image(data) == 255)
    with read_rgb_page(data, 0) as preview:
        assert np.all(np.asarray(preview) == 255)


def test_damaged_tiff():
    with pytest.raises(ValidationError, match="Gambar rusak"):
        validate_upload_payload("scan.tiff", b"II*\x00invalid")
