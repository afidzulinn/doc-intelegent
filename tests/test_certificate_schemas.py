"""Certificate schemas: every type is recognised and read, and what cannot be read goes to review."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.certificate_fields import normalize_amount
from app.certificate_samples import CertificateSample, all_samples, build_sample, render_pdf
from app.certificate_schemas import BASE_FIELDS, SCHEMA_BY_KEY, SCHEMAS, detect_certificate_schema, schema_catalog
from app.db import DatabaseManager
from app.extractors import classify_document, extract_certificate_fields
from app.ingest import IngestService
from app.ingest_worker import IngestWorker
from app.ocr import inspect_pdf_page_or_ocr
from app.security import EncryptedFileStore, create_access_token


def _read(sample: CertificateSample):
    page = inspect_pdf_page_or_ocr(render_pdf(sample), 0, "application/pdf", False)
    fields = extract_certificate_fields(page.words, page.full_text, enable_crop_reocr=False)
    return page, {f.field_name: f for f in fields}


def test_schema_definitions_are_consistent() -> None:
    assert len(SCHEMAS) == len({s.key for s in SCHEMAS}) == 14
    assert {s.group for s in SCHEMAS} == {"transaksi", "legalitas", "agunan"}
    for schema in SCHEMAS:
        names = [f.name for f in schema.fields]
        assert len(names) == len(set(names)), schema.key
        required = {f.name for f in schema.fields if f.required}
        assert {"nomor_sertifikat", "tanggal_terbit"} <= required, schema.key
        for spec in schema.fields:
            assert spec.aliases and all(a == a.upper() for a in spec.aliases), (schema.key, spec.name)
        known = set(names)
        assert all(a in known and b in known for a, b in schema.date_order), schema.key
    assert BASE_FIELDS == ("jenis_sertifikat", "nomor_sertifikat", "penerbit", "tanggal_terbit")
    assert {s["key"] for s in schema_catalog()} == set(SCHEMA_BY_KEY)


@pytest.mark.parametrize("sample", all_samples(), ids=lambda s: s.name)
def test_digital_sample_is_recognised_and_every_field_is_read_exactly(sample: CertificateSample) -> None:
    page, got = _read(sample)
    assert classify_document(page.full_text).doc_type == "sertifikat"
    schema, _ = detect_certificate_schema(page.full_text)
    assert schema is not None and schema.key == sample.schema_key
    for name, want in sample.expected.items():
        assert got[name].field_value == want, name
        assert got[name].status == "ditemukan", name


def test_collateral_and_guarantee_certificates_default_to_confidential() -> None:
    for key, want in (("shm_shgb", "confidential"), ("polis_penjaminan", "confidential"), ("halal", "general"), ("coo_ska", "general")):
        page = inspect_pdf_page_or_ocr(render_pdf(build_sample(key, "id", "colon")), 0, "application/pdf", False)
        assert classify_document(page.full_text).sensitivity == want, key
    # A stamp still wins
    stamped = "RAHASIA " + inspect_pdf_page_or_ocr(render_pdf(build_sample("halal", "id", "colon")), 0, "application/pdf", False).full_text
    assert classify_document(stamped).sensitivity == "confidential"


def test_unknown_wording_never_becomes_a_silent_wrong_value() -> None:
    sample = build_sample("coa", "id", "colon")
    renamed = replace(
        sample,
        lines=tuple(
            ("Kode Dokumen" if label == "Nomor Laporan" else "Barang Uji" if label == "Nama Produk" else label, value)
            for label, value in sample.lines
        ),
    )
    _, got = _read(renamed)
    # Both required fields have no label the schema knows, so a person must fill them in
    assert got["nomor_sertifikat"].field_value is None and got["nomor_sertifikat"].status == "perlu_verifikasi"
    assert got["produk"].field_value is None and got["produk"].status == "perlu_verifikasi"
    # Everything else is still read
    assert got["nomor_batch"].field_value == "KKO-2026-118"


def test_dates_out_of_order_and_amounts_without_currency_go_to_review() -> None:
    sample = build_sample("polis_penjaminan", "id", "colon")
    swapped = replace(
        sample,
        lines=tuple(
            (label, "3 Februari 2028" if label == "Periode Berakhir" else "USD 2,000,000.00" if label == "Nilai Penjaminan" else value)
            for label, value in sample.lines
        ),
    )
    _, got = _read(swapped)
    assert got["tanggal_akhir"].field_value == "2028-02-03" and got["tanggal_akhir"].status == "ditemukan"

    reversed_dates = replace(
        sample,
        lines=tuple((label, "1 Januari 2020" if label == "Periode Berakhir" else value) for label, value in sample.lines),
    )
    _, got = _read(reversed_dates)
    assert got["tanggal_mulai"].status == "perlu_verifikasi" and got["tanggal_akhir"].status == "perlu_verifikasi"
    assert "Urutan tanggal" in (got["tanggal_akhir"].evidence_snippet or "")

    no_currency = replace(
        sample,
        lines=tuple((label, "2.000.000" if label == "Nilai Penjaminan" else value) for label, value in sample.lines),
    )
    _, got = _read(no_currency)
    assert got["nilai_pertanggungan"].field_value == "2000000.00"
    assert got["nilai_pertanggungan"].status == "perlu_verifikasi"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("USD 125,000.00", ("USD 125000.00", True)),
        ("Rp 1.250.000,50", ("IDR 1250000.50", True)),
        ("IDR 2.350", ("IDR 2350.00", True)),
        ("US$ 12,5", ("USD 12.50", True)),
        ("2.000.000", ("2000000.00", False)),
        ("tidak ada angka", (None, False)),
    ],
)
def test_amount_normalisation(raw: str, expected: tuple[str | None, bool]) -> None:
    assert normalize_amount(raw) == expected


def test_a_long_narrative_that_mentions_certificates_is_not_a_certificate() -> None:
    mention = "Kebijakan pembiayaan mewajibkan sertifikat halal, SNI, dan ISO 9001 bagi debitur. "
    narrative = mention + "Debitur wajib melampirkan dokumen pendukung. " * 120
    assert detect_certificate_schema(narrative) == (None, 0.0)
    assert classify_document(narrative).doc_type != "sertifikat"
    # A short mention of several types is ambiguous, so no type is named
    assert detect_certificate_schema(mention)[0] is None


def test_a_procedure_that_names_a_certificate_in_a_sentence_stays_a_narrative_document() -> None:
    from app.demo_seeds import _make_trade_finance_sop_pdf

    pdf = _make_trade_finance_sop_pdf(edition="2026-V2", sla_hours=4, discrepancy_pct=2, approval_billion=25)
    page = inspect_pdf_page_or_ocr(pdf, 0, "application/pdf", False)
    assert "Surat Keterangan Asal" in page.full_text
    assert classify_document(page.full_text).doc_type == "dokumen_umum"


def test_a_certificate_that_only_names_its_type_is_read_as_a_generic_certificate() -> None:
    from app.eximbank_cases import generate_export_certificate_pdf
    import random

    pdf, _ = generate_export_certificate_pdf(random.Random(42), 1)
    page = inspect_pdf_page_or_ocr(pdf, 0, "application/pdf", False)
    fields = extract_certificate_fields(page.words, page.full_text, enable_crop_reocr=False)
    got = {f.field_name: f for f in fields}
    # No type-specific required field is demanded, so nothing is sent to review for missing it
    assert "tipe_sertifikat" not in got
    assert got["nomor_sertifikat"].status == "ditemukan"
    assert not any(f.status == "perlu_verifikasi" and f.field_value is None for f in fields)


def test_uploaded_certificates_land_in_the_database_with_type_fields_and_access_level(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv")
    service = IngestService(db=pg_db, store=store)
    worker = IngestWorker(db=pg_db, store=store, worker_id="cert-worker")
    uploads = {
        key: service.enqueue_upload(f"{key}.pdf", render_pdf(build_sample(key, "id", "colon")), "exim-cert", "u-cert")
        for key in ("polis_penjaminan", "halal", "shm_shgb")
    }
    while worker.process_next_job():
        pass

    with pg_db.owner_session() as s:
        for key, queued in uploads.items():
            row = s.execute(text("SELECT doc_type, sensitivity, status FROM documents WHERE id = :d"), {"d": queued.document_id}).one()
            fields = {
                r.field_name: (r.field_value, r.status, r.is_sensitive)
                for r in s.execute(
                    text("SELECT field_name, field_value, status, is_sensitive FROM extracted_fields WHERE document_id = :d AND is_active"),
                    {"d": queued.document_id},
                ).all()
            }
            sample = build_sample(key, "id", "colon")
            assert row.doc_type == "sertifikat" and row.status == "ready", key
            assert row.sensitivity == SCHEMA_BY_KEY[key].default_sensitivity, key
            assert fields["tipe_sertifikat"][0] == key
            for name, want in sample.expected.items():
                assert fields[name][0] == want, (key, name)
        # Personal names of a land-title holder and an insured party are marked sensitive, and schema_version is recorded
        shm = s.execute(
            text("SELECT is_sensitive, schema_version, ocr_engine FROM extracted_fields WHERE document_id = :d AND field_name = 'pemegang_hak' AND is_active"),
            {"d": uploads["shm_shgb"].document_id},
        ).one()
        assert shm.is_sensitive is True
        assert shm.schema_version is not None and shm.ocr_engine == "pdf_text_layer"

    app = create_app(db=pg_db, store=store)
    client = TestClient(app)
    token = create_access_token("u-cert", "exim-cert", "client", ["doc:read", "confidential:read"])
    headers = {"Authorization": f"Bearer {token}"}
    catalog = client.get("/api/v1/certificate-schemas", headers=headers).json()["schemas"]
    assert len(catalog) == 14
    assert client.get("/api/v1/certificate-schemas").status_code == 401
