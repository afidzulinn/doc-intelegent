"""One stored page as the reader saw it, rebuilt for a person who wants to point at it.

The words come from the encrypted reading cache written at ingest, so nothing is read again. For a
scanned page the image is rebuilt with the same straightening and quarter turn the ingest applied,
which makes a box drawn on it line up with the stored words.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import cv2
import fitz
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ocr import OCRWord, render_reading_image
from app.region_reading import PageView
from app.security import EncryptedFileStore

OCR_METHOD = "paddleocr_ppocrv5"
DISPLAY_DPI = 150


@dataclass
class StoredPage:
    document_id: str
    doc_type: str
    sensitivity: str
    version_id: str
    page_num: int
    scanned: bool
    raw: bytes
    mime_type: str
    rotation_deg: int
    words: list[OCRWord]

    @property
    def is_identity(self) -> bool:
        return self.sensitivity == "sensitive_pii" or self.doc_type in ("ktp", "kk")

    def view(self) -> PageView:
        if self.scanned:
            image = render_reading_image(self.raw, self.page_num - 1, self.mime_type, self.rotation_deg)
            return PageView(self.page_num, self.words, (float(image.shape[1]), float(image.shape[0])), image)
        with fitz.open(stream=self.raw, filetype="pdf") as pdf:
            rect = pdf[self.page_num - 1].rect
        return PageView(self.page_num, self.words, (float(rect.width), float(rect.height)))

    def png(self) -> bytes:
        """The picture a person draws on. Same proportions as the view, so fractions carry over."""
        if self.scanned:
            ok, buffer = cv2.imencode(".png", self.view().image)
            if not ok:
                raise ValueError("Gambar halaman gagal dibuat")
            return buffer.tobytes()
        with fitz.open(stream=self.raw, filetype="pdf") as pdf:
            return pdf[self.page_num - 1].get_pixmap(dpi=DISPLAY_DPI, alpha=False).tobytes("png")


def load_stored_page(session: Session, store: EncryptedFileStore, document_id: str, page_num: int) -> StoredPage | None:
    """The active version's page, or None when the caller may not see the document or it has no such page."""
    row = session.execute(
        text(
            """
            SELECT d.doc_type, d.sensitivity, d.mime_type, v.id AS version_id, v.storage_key,
                   p.extraction_method, p.rotation_deg, p.encrypted_ocr_key
            FROM documents d
            JOIN document_versions v ON v.id = d.active_version_id
            JOIN document_pages p ON p.version_id = v.id AND p.page_num = :page
            WHERE d.id = :doc AND d.status IN ('ready', 'needs_review')
            """
        ),
        {"doc": document_id, "page": page_num},
    ).one_or_none()
    if row is None or not row.encrypted_ocr_key or not store.exists(row.encrypted_ocr_key):
        return None
    cached = json.loads(store.read_bytes(row.encrypted_ocr_key).decode("utf-8"))
    words = [OCRWord(word["text"], word["bbox"], word["confidence"]) for word in cached["words"]]
    return StoredPage(
        document_id=document_id,
        doc_type=row.doc_type,
        sensitivity=row.sensitivity,
        version_id=row.version_id,
        page_num=page_num,
        scanned=row.extraction_method == OCR_METHOD,
        raw=store.read_bytes(row.storage_key),
        mime_type=row.mime_type,
        rotation_deg=int(row.rotation_deg or 0),
        words=words,
    )
