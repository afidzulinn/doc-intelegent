"""Indra OCR (datalab-to/indra 1.2.0) as an OCR engine. It runs in .venv-indra because it needs
numpy 2 and OpenCV 5; the page goes to it over a pipe, never through a file. Synthetic text only."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.ocr import _words_from_ocr_lists
from app.ocr_engines import ENGINES
from app.ocr_indra import IndraPipeline, indra_installed
from app.ocr_runtime import _build_pipeline

NIK = "3208111303687480"


def _page() -> np.ndarray:
    img = np.full((300, 1000, 3), 255, np.uint8)
    for i, text in enumerate(["PROVINSI JAWA BARAT", f"NIK : {NIK}", "Nama : WINDA ASTUTI"]):
        cv2.putText(img, text, (30, 60 + 60 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2)
    return img


@pytest.mark.skipif(not indra_installed(), reason=".venv-indra or models/indra is missing")
def test_indra_reads_a_page_into_positioned_words() -> None:
    pipe = IndraPipeline(threads=2)
    try:
        res = pipe.predict(_page())[0]["res"]
    finally:
        pipe.close()
    words, _, _ = _words_from_ocr_lists(res["rec_texts"], res["rec_scores"], res["rec_polys"], res["rec_word_spans"])
    by_text = {w.text: w for w in words}
    assert NIK in by_text and "WINDA" in by_text
    assert by_text["NIK"].bbox[2] < by_text[NIK].bbox[0]


@pytest.mark.skipif(not indra_installed(), reason=".venv-indra or models/indra is missing")
def test_a_sideways_page_is_reported_so_the_application_turns_it() -> None:
    # app.ocr turns a page only when the engine says it is sideways; without this, a scan lying
    # on its side was read as it lay and lost most of its words.
    pipe = IndraPipeline(threads=2)
    try:
        page = np.vstack([_page()] * 3)
        _, _, sideways = pipe.predict_page(cv2.rotate(page, cv2.ROTATE_90_CLOCKWISE), abort_if_sideways=0.5)
        res, _, upright_sideways = pipe.predict_page(page, abort_if_sideways=0.5)
    finally:
        pipe.close()
    assert sideways is True
    assert upright_sideways is False and any(NIK in text for text in res["rec_texts"])


def test_indra_only_runs_on_the_processor() -> None:
    with pytest.raises(ValueError):
        _build_pipeline(ENGINES["indra"], "onnxruntime", "gpu")
