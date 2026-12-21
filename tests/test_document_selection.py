"""Document type selection: catalog, page types under a selection, and splitting a mixed file."""
from __future__ import annotations

import pytest

from app.bundle import Segment, assign_page_types, plan_segments
from app.doc_catalog import CATALOG, marker_score, parse_selection
from app.ocr import OCRWord, PageInspectionResult
from app.structured.v2 import ALL_COLUMNS, ALL_REQUIRED, mapping

KTP_TEXT = (
    "PROVINSI JAWA TENGAH\nKABUPATEN CONTOH\nNIK : 3301010101900001\nNama : BUDI CONTOH\n"
    "Tempat/Tgl Lahir : CONTOH, 01-01-1990\nJenis Kelamin : LAKI-LAKI\nBerlaku Hingga : SEUMUR HIDUP"
)
KK_TEXT = (
    "KARTU KELUARGA No. 3301010101900099\nNama Kepala Keluarga : BUDI CONTOH\n"
    "Status Hubungan Dalam Keluarga\n3301010101900001 BUDI CONTOH\n3301014101920002 SITI CONTOH"
)
LETTER_TEXT = "Dengan hormat bersama surat ini kami sampaikan berkas pengajuan untuk diperiksa lebih lanjut oleh petugas"
RECEIPT_TEXT = "DETAIL PESANAN\nNAMA BARANG JUMLAH HARGA\nLENSA 1 537,000\nTotal Belanja 2,182,500"


def page(num: int, text: str) -> PageInspectionResult:
    words = [OCRWord(token, [10.0 * i, 10.0, 10.0 * i + 9, 20.0]) for i, token in enumerate(text.split())]
    return PageInspectionResult(num, "digital_text", 1.0, words=words, full_text=text)


def test_selection_is_normalised_and_unknown_keys_are_refused() -> None:
    assert parse_selection(["KTP", "kk", "ktp"]) == ("ktp", "kk")
    assert parse_selection(["ktp, invoice_kesehatan"]) == ("ktp", "invoice_kesehatan")
    assert parse_selection(None) == ()
    assert parse_selection([""]) == ()
    with pytest.raises(ValueError):
        parse_selection(["paspor_palsu"])
    with pytest.raises(ValueError):
        parse_selection(["campuran"])


def test_catalog_covers_every_contract_kind_and_health_data_is_personal() -> None:
    assert set(ALL_COLUMNS) <= set(CATALOG)
    assert CATALOG["invoice_kesehatan"].sensitivity == "sensitive_pii"
    assert CATALOG["akta_lahir"].sensitivity == "sensitive_pii"
    assert CATALOG["ktp"].single_page and not CATALOG["invoice_kesehatan"].single_page
    assert ALL_REQUIRED["invoice_kesehatan"] == ("total",)
    assert mapping("akta_lahir")["view"] == "hasil_akta_lahir"
    assert mapping("ktp")["version"] == "structured-1"
    assert mapping("tidak_ada") is None
    assert marker_score("akta_lahir", "KUTIPAN AKTA KELAHIRAN telah lahir") > marker_score("ktp", "KUTIPAN AKTA KELAHIRAN")


def test_without_selection_page_types_are_unchanged() -> None:
    pages = [page(1, KTP_TEXT), page(2, LETTER_TEXT)]
    assert assign_page_types(pages, ()) == {1: "ktp", 2: "dokumen_umum"}


def test_pages_outside_the_selection_are_skipped() -> None:
    pages = [page(1, KTP_TEXT), page(2, KK_TEXT)]
    types = assign_page_types(pages, ("ktp",))
    assert types == {1: "ktp", 2: "dilewati"}
    assert plan_segments(pages, types) == [Segment("ktp", (1,))]


def test_a_single_selected_type_claims_unlabelled_readable_pages() -> None:
    pages = [page(1, RECEIPT_TEXT), page(2, "")]
    assert assign_page_types(pages, ("invoice_kesehatan",)) == {1: "invoice_kesehatan", 2: "unrecognized"}


def test_with_several_types_an_unknown_page_goes_to_the_best_marker_or_stays_unknown() -> None:
    pages = [page(1, RECEIPT_TEXT), page(2, LETTER_TEXT)]
    assert assign_page_types(pages, ("ktp", "invoice_kesehatan")) == {1: "invoice_kesehatan", 2: "unrecognized"}


def test_two_identity_cards_become_two_documents() -> None:
    pages = [page(1, KTP_TEXT), page(2, KTP_TEXT), page(3, KK_TEXT)]
    types = assign_page_types(pages, ("ktp", "kk"))
    assert plan_segments(pages, types) == [Segment("ktp", (1,)), Segment("ktp", (2,)), Segment("kk", (3,))]


def test_an_invoice_runs_until_the_page_with_its_total() -> None:
    first = "RUMAH SAKIT CONTOH\nRINCIAN BIAYA\nUraian Biaya\nKamar 1 500,000"
    pages = [page(1, first), page(2, RECEIPT_TEXT), page(3, RECEIPT_TEXT)]
    types = {1: "invoice_kesehatan", 2: "invoice_kesehatan", 3: "invoice_kesehatan"}
    assert plan_segments(pages, types) == [Segment("invoice_kesehatan", (1, 2)), Segment("invoice_kesehatan", (3,))]


def test_general_pages_in_a_row_stay_together() -> None:
    pages = [page(1, LETTER_TEXT), page(2, LETTER_TEXT), page(3, KTP_TEXT)]
    types = {1: "dokumen_umum", 2: "dokumen_umum", 3: "ktp"}
    assert plan_segments(pages, types) == [Segment("dokumen_umum", (1, 2)), Segment("ktp", (3,))]


# ---------------------------------------------------------------- worker and API, with PostgreSQL

def _text_pdf(pages: list[str]) -> bytes:
    import fitz

    with fitz.open() as pdf:
        for body in pages:
            sheet = pdf.new_page(width=595, height=842)
            for row, line in enumerate(body.splitlines()):
                sheet.insert_text((50, 80 + 22 * row), line, fontsize=12)
        return pdf.tobytes()


def _children(pg_db, parent_id: str) -> list:
    from sqlalchemy import text

    with pg_db.owner_session() as s:
        return s.execute(text("""
            SELECT id, doc_type, status, source_pages, requested_types, filename FROM documents
            WHERE parent_id = :p ORDER BY source_pages[1]
        """), {"p": parent_id}).all()


def _drain(worker) -> None:
    while worker.process_next_job():
        pass


def test_selected_identity_cards_in_one_pdf_become_separate_documents(pg_db, tmp_path) -> None:
    from sqlalchemy import text

    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore

    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(db=pg_db, store=store)
    queued = service.enqueue_upload("berkas.pdf", _text_pdf([KTP_TEXT, KTP_TEXT, KK_TEXT]), "corp-a", "u-1",
                                    requested_types=("ktp",))
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-1")
    _drain(worker)

    with pg_db.owner_session() as s:
        parent = s.execute(text("SELECT doc_type, status, sensitivity FROM documents WHERE id = :d"),
                           {"d": queued.document_id}).one()
        page_types = s.execute(text("SELECT page_num, page_doc_type FROM document_pages WHERE version_id = :v ORDER BY page_num"),
                               {"v": queued.version_id}).all()
        parent_fields = s.scalar(text("SELECT count(*) FROM extracted_fields WHERE document_id = :d"),
                                 {"d": queued.document_id})
    assert (parent.doc_type, parent.status, parent.sensitivity) == ("campuran", "split", "sensitive_pii")
    assert [t for _, t in page_types] == ["ktp", "ktp", "dilewati"]
    assert parent_fields == 0

    children = _children(pg_db, queued.document_id)
    assert [list(c.source_pages) for c in children] == [[1], [2]]
    assert all(c.doc_type == "ktp" and c.status in ("ready", "needs_review") for c in children)
    assert all(c.requested_types == ["ktp"] for c in children)
    assert children[0].filename == "berkas (KTP, hal. 1).pdf"

    # A retried job on the same version adds no second set of children.
    with pg_db.owner_session() as s:
        s.execute(text("UPDATE ingest_jobs SET status = 'queued' WHERE version_id = :v"), {"v": queued.version_id})
    _drain(worker)
    assert len(_children(pg_db, queued.document_id)) == 2


def test_a_file_without_selection_is_split_per_detected_document(pg_db, tmp_path) -> None:
    from sqlalchemy import text

    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore

    store = EncryptedFileStore(tmp_path / "private")
    queued = IngestService(db=pg_db, store=store).enqueue_upload(
        "berkas.pdf", _text_pdf([KTP_TEXT, KTP_TEXT, KK_TEXT]), "corp-a", "u-1")
    _drain(IngestWorker(db=pg_db, store=store, worker_id="w-1"))
    with pg_db.owner_session() as s:
        parent = s.execute(text("SELECT doc_type, status, requested_types FROM documents WHERE id = :d"),
                           {"d": queued.document_id}).one()
    assert (parent.doc_type, parent.status, parent.requested_types) == ("campuran", "split", None)
    children = _children(pg_db, queued.document_id)
    assert [(c.doc_type, list(c.source_pages), c.requested_types) for c in children] == [
        ("ktp", [1], ["ktp"]), ("ktp", [2], ["ktp"]), ("kk", [3], ["kk"])]
    assert all(c.status in ("ready", "needs_review") for c in children)


def test_a_single_document_without_selection_is_read_in_place(pg_db, tmp_path) -> None:
    from sqlalchemy import text

    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore

    store = EncryptedFileStore(tmp_path / "private")
    queued = IngestService(db=pg_db, store=store).enqueue_upload("berkas.pdf", _text_pdf([KTP_TEXT]), "corp-a", "u-1")
    _drain(IngestWorker(db=pg_db, store=store, worker_id="w-1"))
    with pg_db.owner_session() as s:
        status, kind, requested = s.execute(text("SELECT status, doc_type, requested_types FROM documents WHERE id = :d"),
                                            {"d": queued.document_id}).one()
    assert (kind, requested) == ("ktp", None) and status in ("ready", "needs_review")
    assert _children(pg_db, queued.document_id) == []


def test_upload_api_validates_the_selection_and_lists_children(pg_db, tmp_path) -> None:
    from fastapi.testclient import TestClient

    from app.accounts import upsert_account
    from app.api import create_app
    from app.ingest import IngestWorker
    from app.security import EncryptedFileStore

    store = EncryptedFileStore(tmp_path / "private")
    client = TestClient(create_app(db=pg_db, store=store))
    upsert_account(pg_db, username="petugas", password="PasswordPetugas123!", tenant_id="corp-a", role="client",
                   permissions=["doc:upload", "doc:read", "pii:read_sensitive", "confidential:read"])
    token = client.post("/api/v1/auth/login", json={"username": "petugas", "password": "PasswordPetugas123!"}).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}

    types = client.get("/api/v1/document-types", headers=auth).json()["types"]
    assert {"ktp", "kk", "akta_lahir", "invoice_kesehatan"} <= {t["key"] for t in types}

    pdf = _text_pdf([KTP_TEXT, KTP_TEXT])
    refused = client.post("/api/v1/documents/batch", headers=auth, files={"files": ("a.pdf", pdf, "application/pdf")},
                          data={"doc_types": "ktp,paspor_palsu"})
    assert refused.status_code == 422

    accepted = client.post("/api/v1/documents/batch", headers=auth, files={"files": ("a.pdf", pdf, "application/pdf")},
                           data={"doc_types": ["ktp"]})
    assert accepted.status_code == 202
    parent_id = accepted.json()["documents"][0]["document_id"]
    _drain(IngestWorker(db=pg_db, store=store, worker_id="w-1"))

    detail = client.get(f"/api/v1/documents/{parent_id}", headers=auth).json()
    assert detail["status"] == "split" and detail["requested_types"] == ["ktp"]
    assert [c["source_pages"] for c in detail["children"]] == [[1], [2]]
    child = client.get(f"/api/v1/documents/{detail['children'][0]['document_id']}", headers=auth).json()
    assert child["parent"] == {"document_id": parent_id, "filename": "a.pdf"} and child["source_pages"] == [1]


def _cells_pdf(pages: list[list[list[tuple[float, str]]]]) -> bytes:
    """Digital PDF where each cell starts at its own x, so table columns survive the text layer."""
    import fitz

    with fitz.open() as pdf:
        for rows in pages:
            sheet = pdf.new_page(width=600, height=900)
            for r, row in enumerate(rows):
                for x, cell in row:
                    sheet.insert_text((x, 52 + 30 * r), cell, fontsize=10)
        return pdf.tobytes()


@pytest.mark.parametrize("agent", ["off", "assisted"])
def test_birth_certificate_and_health_bill_in_one_pdf_run_their_own_readers(pg_db, tmp_path, monkeypatch, agent) -> None:
    from sqlalchemy import text

    from app.config import settings

    monkeypatch.setattr(settings, "ocr_device", "cpu")
    monkeypatch.setattr(settings, "agentic_ocr_enabled", agent != "off")
    monkeypatch.setattr(settings, "agentic_ocr_mode", agent)
    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore
    from test_document_readers import AKTA_ROWS, STATEMENT_ROWS

    store = EncryptedFileStore(tmp_path / "private")
    queued = IngestService(db=pg_db, store=store).enqueue_upload(
        "klaim.pdf", _cells_pdf([AKTA_ROWS, STATEMENT_ROWS]), "corp-a", "u-1",
        requested_types=("akta_lahir", "invoice_kesehatan"))
    _drain(IngestWorker(db=pg_db, store=store, worker_id="w-1"))

    children = _children(pg_db, queued.document_id)
    assert [(c.doc_type, list(c.source_pages)) for c in children] == [("akta_lahir", [1]), ("invoice_kesehatan", [2])]
    assert all(c.status in ("ready", "needs_review") for c in children)
    with pg_db.owner_session() as s:
        akta = dict(s.execute(text("SELECT field_name, field_value FROM extracted_fields WHERE document_id = :d"),
                              {"d": children[0].id}).all())
        bill = dict(s.execute(text("SELECT field_name, field_value FROM extracted_fields WHERE document_id = :d"),
                              {"d": children[1].id}).all())
        # The view lists reviewed and delivered results only; here it must at least expose the lineage columns.
        view = s.execute(text("SELECT nomor_akta, parent_id, source_pages FROM hasil_akta_lahir LIMIT 0")).keys()
    assert akta["nomor_akta"] == "3374-LT-15012015-0007" and akta["tanggal_lahir"] == "2015-01-12"
    assert bill["total"] == "1301.00" and bill["rincian.1.kode"] == "92250"
    assert list(view) == ["nomor_akta", "parent_id", "source_pages"]


def test_one_selected_document_with_other_pages_is_read_in_place(pg_db, tmp_path) -> None:
    from sqlalchemy import text

    from app.ingest import IngestService, IngestWorker
    from app.security import EncryptedFileStore

    store = EncryptedFileStore(tmp_path / "private")
    queued = IngestService(db=pg_db, store=store).enqueue_upload(
        "berkas.pdf", _text_pdf([KTP_TEXT, KK_TEXT]), "corp-a", "u-1", requested_types=("ktp",))
    _drain(IngestWorker(db=pg_db, store=store, worker_id="w-1"))
    with pg_db.owner_session() as s:
        kind, status = s.execute(text("SELECT doc_type, status FROM documents WHERE id = :d"), {"d": queued.document_id}).one()
        types = s.scalars(text("SELECT page_doc_type FROM document_pages WHERE version_id = :v ORDER BY page_num"),
                          {"v": queued.version_id}).all()
    assert kind == "ktp" and status in ("ready", "needs_review")
    assert types == ["ktp", "dilewati"]
    assert _children(pg_db, queued.document_id) == []
