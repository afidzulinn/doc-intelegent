"""Learning from a person: a box drawn on a page, or a typed correction, becomes a lesson for later files."""

from __future__ import annotations

import difflib
from dataclasses import replace
from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from app.api import create_app
from app.certificate_samples import CertificateSample, build_sample, render_pdf
from app.db import DatabaseManager
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.ocr import OCRWord
from app.page_views import StoredPage, load_stored_page
from app.region_reading import PageView, anchor_for, anchor_matches, find_value_box, read_region, relative_box
from app.security import EncryptedFileStore, Principal, create_access_token

PERMS = ["doc:read", "doc:review", "confidential:read", "pii:read_sensitive", "pii:read_unmasked"]


def test_no_highlight_when_image_and_reading_frames_differ() -> None:
    with fitz.open() as pdf:
        sheet = pdf.new_page(width=320, height=200)
        page = StoredPage("sample", "dokumen_umum", "internal", "v1", 1, False,
                          pdf.tobytes(), "application/pdf", 0, [])
        assert page.reading_image()[1] is None
        assert replace(page, reading_size=(200, 320)).reading_image()[1] is None
        assert replace(page, reading_size=(320, 200)).reading_image()[1] == (320, 200)
        sheet.set_rotation(90)
        png, size = replace(page, raw=pdf.tobytes(), reading_size=(200, 320)).reading_image()
        assert png.startswith(b"\x89PNG") and size is None
    assert replace(page, doc_type="npwp").is_identity


def _view() -> PageView:
    words = [
        OCRWord("Nomor", [50, 100, 110, 116]), OCRWord("Polis", [116, 100, 160, 116]), OCRWord(":", [164, 100, 168, 116]),
        OCRWord("ECI/2026/7", [200, 100, 300, 116]),
        OCRWord("Pelabuhan", [50, 140, 130, 156]), OCRWord("Muat", [136, 140, 176, 156]), OCRWord("Tanjung", [200, 140, 262, 156]), OCRWord("Priok", [268, 140, 310, 156]),
        OCRWord("Catatan", [50, 180, 110, 196]), OCRWord("ECI/2026/7", [200, 180, 300, 196]),
    ]
    return PageView(1, words, (600.0, 800.0))


def test_reading_a_box_and_its_label() -> None:
    view = _view()
    box = [195 / 600, 136 / 800, 315 / 600, 160 / 800]
    read = read_region(view, box)
    assert (read.text, read.source) == ("Tanjung Priok", "teks")
    assert anchor_for(view, box) == "Pelabuhan Muat"
    assert anchor_matches(view, box, "Pelabuhan Muat") and anchor_matches(view, box, "PELABUHAN MUAT:")
    assert not anchor_matches(view, box, "Nomor Polis") and not anchor_matches(view, box, "")
    # An empty part of the page reads as nothing, and a text-layer page has no image to read again
    assert read_region(view, [0.7, 0.7, 0.9, 0.8]).text == ""

    found = find_value_box(view, lambda span: span == "Tanjung Priok")
    assert found is not None and read_region(view, found).text == "Tanjung Priok"
    # A value printed in two places cannot be pinned down, so nothing is learned from it
    assert find_value_box(view, lambda span: span == "ECI/2026/7") is None
    assert find_value_box(view, lambda span: span == "Belawan") is None


def _with_port(sample: CertificateSample, port: str) -> CertificateSample:
    return replace(sample, lines=(*sample.lines, ("Pelabuhan Muat", port)))


def _field(client: TestClient, headers: dict[str, str], document_id: str, name: str) -> dict | None:
    detail = client.get(f"/api/v1/documents/{document_id}", headers=headers).json()
    return next((f for f in detail["fields"] if f["field_name"] == name), None)


def test_a_drawn_box_teaches_later_documents_of_the_same_kind(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    service = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="teach-worker")

    def ingest(name: str, sample: CertificateSample) -> str:
        document_id = service.enqueue_upload(name, render_pdf(sample), "teach-t", "u-teach").document_id
        while worker.process_next_job():
            pass
        return document_id

    client = TestClient(create_app(db=pg_db, store=store))
    headers = {"Authorization": "Bearer " + create_access_token("u-teach", "teach-t", "admin", PERMS)}
    principal = Principal("u-teach", "teach-t", "admin", frozenset(PERMS))

    first = ingest("polis-a.pdf", _with_port(build_sample("polis_penjaminan", "id", "colon"), "Tanjung Priok"))
    assert _field(client, headers, first, "pelabuhan_muat") is None  # no schema knows this label

    # The page picture a person draws on, and the box around the value they point at
    image = client.get(f"/api/v1/documents/{first}/pages/1/reading-image", headers=headers)
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    with pg_db.principal_session(principal) as session:
        view = load_stored_page(session, store, first, 1).view()
    assert image.headers["cache-control"] == "no-store"
    assert tuple(float(image.headers["x-reading-" + k]) for k in ("width", "height")) == view.size
    stale = client.get(f"/api/v1/documents/{first}/pages/1/reading-image", headers=headers,
                       params={"version_id": "stale"})
    assert stale.status_code == 409
    port_words = [w for w in view.words if w.text in ("Tanjung", "Priok")]
    box = relative_box(view, [min(w.bbox[0] for w in port_words), min(w.bbox[1] for w in port_words), max(w.bbox[2] for w in port_words), max(w.bbox[3] for w in port_words)])

    read = client.post(f"/api/v1/documents/{first}/regions/read", headers=headers, json={"page_num": 1, "bbox": box}).json()
    assert read["text"] == "Tanjung Priok" and read["valid"] is True
    assert client.post(f"/api/v1/documents/{first}/regions/read", headers=headers, json={"page_num": 1, "bbox": [0.5, 0.5, 0.5, 0.5]}).status_code == 422

    taught = client.post(f"/api/v1/documents/{first}/regions", headers=headers, json={"page_num": 1, "bbox": box, "value": read["value"], "label": "Pelabuhan muat"})
    assert taught.status_code == 200, taught.text
    assert taught.json()["doc_kind"] == "sertifikat:polis_penjaminan"
    assert _field(client, headers, first, "pelabuhan_muat")["field_value"] == "Tanjung Priok"
    lessons = client.get("/api/v1/lessons", headers=headers).json()["lessons"]
    assert [(lesson["field_name"], lesson["label"], lesson["source"], lesson["has_anchor"]) for lesson in lessons] == [("pelabuhan_muat", "Pelabuhan muat", "digambar", True)]

    # Same kind, same layout, different value: read from the taught place and accepted
    second = ingest("polis-b.pdf", _with_port(build_sample("polis_penjaminan", "id", "colon"), "Belawan"))
    learned = _field(client, headers, second, "pelabuhan_muat")
    assert learned is not None and (learned["field_value"], learned["status"]) == ("Belawan", "ditemukan")
    assert learned["schema_version"] == "taught-region-v1"
    assert client.get(f"/api/v1/documents/{second}", headers=headers).json()["status"] == "ready"

    # Same kind, other layout: whatever sits under the old box is never accepted without a person
    third = ingest("polis-c.pdf", _with_port(build_sample("polis_penjaminan", "id", "stacked"), "Semarang"))
    guessed = _field(client, headers, third, "pelabuhan_muat")
    assert guessed is None or guessed["status"] == "perlu_verifikasi"

    # Another kind of certificate is untouched by the lesson
    other = ingest("halal.pdf", _with_port(build_sample("halal", "id", "colon"), "Belawan"))
    assert _field(client, headers, other, "pelabuhan_muat") is None

    # A typed correction is located on the page afterwards and becomes a lesson of its own
    buyer = _field(client, headers, first, "pembeli_luar_negeri")
    patch = client.patch(
        f"/api/v1/documents/{first}/review", headers=headers,
        json={"target_type": "field", "target_id": buyer["id"], "new_value": buyer["field_value"], "reason": "Cocok dengan halaman"},
    )
    assert patch.status_code == 200
    sources = {lesson["field_name"]: lesson["source"] for lesson in client.get("/api/v1/lessons", headers=headers).json()["lessons"]}
    assert sources == {"pelabuhan_muat": "digambar", "pembeli_luar_negeri": "koreksi"}

    # Lessons stay inside the workspace, and a person can make the system forget one
    outsider = {"Authorization": "Bearer " + create_access_token("u-x", "other-t", "admin", PERMS)}
    assert client.get("/api/v1/lessons", headers=outsider).json()["lessons"] == []
    lesson_id = taught.json()["lesson_id"]
    assert client.delete(f"/api/v1/lessons/{lesson_id}", headers=outsider).status_code == 404
    assert client.delete(f"/api/v1/lessons/{lesson_id}", headers=headers).json() == {"deleted": True}
    assert client.delete(f"/api/v1/lessons/{lesson_id}", headers=headers).status_code == 404
    fourth = ingest("polis-d.pdf", _with_port(build_sample("polis_penjaminan", "id", "colon"), "Makassar"))
    assert _field(client, headers, fourth, "pelabuhan_muat") is None


def test_scanned_page_image_lines_up_with_the_stored_words(pg_db: DatabaseManager, tmp_path: Path) -> None:
    """On a scan, the picture a person draws on must have the geometry of the words read at ingest."""
    import numpy as np

    from scripts.evaluate_certificate_schemas import degrade_to_scan

    store = EncryptedFileStore(tmp_path / "priv")
    scan = degrade_to_scan(render_pdf(build_sample("halal", "id", "colon")), np.random.default_rng(7))
    document_id = IngestService(db=pg_db, store=store).enqueue_upload("halal-scan.jpg", scan, "teach-t", "u-teach").document_id
    worker = IngestWorker(db=pg_db, store=store, worker_id="teach-scan-worker")
    while worker.process_next_job():
        pass

    with pg_db.principal_session(Principal("u-teach", "teach-t", "admin", frozenset(PERMS))) as session:
        page = load_stored_page(session, store, document_id, 1)
    assert page is not None and page.scanned
    view = page.view()
    assert view.image is not None and view.size == (float(view.image.shape[1]), float(view.image.shape[0]))

    target = max((w for w in view.words if w.text.isalnum() and len(w.text) >= 6), key=lambda w: len(w.text))
    box = relative_box(view, target.bbox)
    assert target.text in read_region(view, box).text
    # With the stored words taken away, that part of the picture is read again and says the same thing
    again = read_region(PageView(view.page_num, [], view.size, view.image), box)
    # (a cut-out may lose a thin edge letter, which is why such values always go to a person)
    assert again.source == "baca_ulang"
    assert difflib.SequenceMatcher(None, target.text.casefold(), again.text.casefold().replace(" ", "")).ratio() >= 0.85
