"""End-to-end tests for NPWP extraction, auditable validation rules, export, Review/Spot-Check queues, and Read -> Learn -> Release AutoML gates."""

from __future__ import annotations

import csv
import io
import json
import uuid
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.db import DatabaseManager
from app.extractors import (
    classify_document,
    extract_certificate_fields,
    extract_npwp_fields,
)
from app.ingest_pipeline import extract_version
from app.ml_loop import deterministic_label_split, record_shadow_comparison_for_document
from app.ocr import OCRWord, PageInspectionResult
from app.security import EncryptedFileStore, create_access_token, mask_sensitive_field


def _words_from_lines(lines: list[tuple[str, float]], start_y: float = 20.0, step_y: float = 28.0) -> list[OCRWord]:
    words: list[OCRWord] = []
    for idx, (line, conf) in enumerate(lines):
        y1 = start_y + idx * step_y
        y2 = y1 + 18.0
        x = 20.0
        for tok in line.split():
            w = max(14.0, len(tok) * 9.0)
            words.append(OCRWord(text=tok, bbox=[x, y1, x + w, y2], confidence=conf))
            x += w + 8.0
    return words


def test_npwp_classification_extraction_double_read_and_masking(tmp_path: Path) -> None:
    text_15 = (
        "KEMENTERIAN KEUANGAN REPUBLIK INDONESIA\n"
        "DIREKTORAT JENDERAL PAJAK\n"
        "NOMOR POKOK WAJIB PAJAK\n"
        "NPWP : 01.234.567.8-091.000\n"
        "NAMA : PT NUSANTARA EKSPOR MANDIRI\n"
        "ALAMAT : JL. SUDIRMAN KAV. 12 JAKARTA\n"
        "KPP PRATAMA JAKARTA SETIABUDI SATU\n"
        "TERDAFTAR : 14-05-2021"
    )
    cls_15 = classify_document(text_15)
    assert cls_15.doc_type == "npwp"
    assert cls_15.sensitivity == "sensitive_pii"

    words_15 = _words_from_lines([(ln, 0.96) for ln in text_15.splitlines()])
    fields_15 = {f.field_name: f for f in extract_npwp_fields(words_15)}
    assert fields_15["nomor_npwp"].field_value == "01.234.567.8-091.000"
    assert fields_15["nomor_npwp"].status == "ditemukan"
    assert fields_15["nomor_npwp"].is_sensitive is True
    assert fields_15["nama_wajib_pajak"].field_value == "PT NUSANTARA EKSPOR MANDIRI"
    assert fields_15["nama_wajib_pajak"].status == "ditemukan"
    assert fields_15["kpp"].field_value == "KPP PRATAMA JAKARTA SETIABUDI SATU"
    assert fields_15["tanggal_terdaftar"].field_value == "2021-05-14"
    assert all(f.is_sensitive for f in fields_15.values())

    # PII masking on nomor_npwp
    masked = mask_sensitive_field("nomor_npwp", "01.234.567.8-091.000", is_sensitive=True, allow_unmasked=False)
    assert masked is not None and masked.endswith(".000") and "234" not in masked

    # NPWP16 with valid 16-digit NIK-NPWP
    text_16 = (
        "DIREKTORAT JENDERAL PAJAK\n"
        "NPWP : 3171011508900001\n"
        "NIK : 3171011508900001\n"
        "NAMA WAJIB PAJAK : BUDI SANTOSO\n"
        "ALAMAT : JL. MERDEKA NO. 8 BANDUNG\n"
        "KPP : KPP PRATAMA BANDUNG CIBEUNYING\n"
        "TANGGAL TERDAFTAR : 01-02-2024"
    )
    cls_16 = classify_document(text_16)
    assert cls_16.doc_type == "npwp"
    assert cls_16.sensitivity == "sensitive_pii"

    words_16 = _words_from_lines([(ln, 0.95) for ln in text_16.splitlines()])
    fields_16 = {f.field_name: f for f in extract_npwp_fields(words_16)}
    assert fields_16["nomor_npwp"].field_value == "3171011508900001"
    assert fields_16["nomor_npwp"].status == "ditemukan"
    assert fields_16["nik"].field_value == "3171011508900001"
    assert fields_16["nama_wajib_pajak"].field_value == "BUDI SANTOSO"

    # Low-confidence scan double-read disagreement routes nomor_npwp to perlu_verifikasi
    words_low = _words_from_lines(
        [
            ("DIREKTORAT JENDERAL PAJAK", 0.96),
            ("NPWP : 01.234.567.8-091.000", 0.86),
            ("NAMA : PT NUSANTARA EKSPOR", 0.95),
        ]
    )
    dummy_img = np.full((200, 600, 3), 255, dtype=np.uint8)
    with patch("app.extractors.reocr_field_crop", return_value=("01.234.567.8-091.999", 0.91)) as mocked:
        disagreed = {f.field_name: f for f in extract_npwp_fields(words_low, page_image=dummy_img)}
    assert mocked.called
    assert disagreed["nomor_npwp"].status == "perlu_verifikasi"

    # Missing required nama_wajib_pajak routes document to needs_review in pipeline
    missing_name_text = "DIREKTORAT JENDERAL PAJAK\nNPWP : 01.234.567.8-091.000"
    page = PageInspectionResult(
        page_num=1,
        extraction_method="digital_text",
        text_quality_score=0.98,
        words=_words_from_lines([(ln, 0.98) for ln in missing_name_text.splitlines()]),
        full_text=missing_name_text,
    )
    store = EncryptedFileStore(tmp_path / "npwp_priv")
    extracted = extract_version([page], store, "t1/d1/v1")
    assert extracted.classification.doc_type == "npwp"
    assert extracted.classification.sensitivity == "sensitive_pii"
    assert extracted.fields["nama_wajib_pajak"][0].status == "tidak_ditemukan"
    assert extracted.status == "needs_review"


def test_auditable_certificate_rules_expiry_before_issue_and_numeric_double_read() -> None:
    cert_text = (
        "SERTIFIKAT PENGUJIAN MUTU\n"
        "Jenis Sertifikat : Sertifikat Mutu Ekspor\n"
        "Nomor Sertifikat : CERT-2026-0099\n"
        "Penerbit : Balai Pengujian Mutu\n"
        "Tanggal Terbit : 20-05-2026\n"
        "Berlaku Sampai : 10-05-2026"
    )
    words = _words_from_lines([(ln, 0.97) for ln in cert_text.splitlines()])
    fields = {f.field_name: f for f in extract_certificate_fields(words, cert_text, page_num=1)}
    assert fields["tanggal_terbit"].field_value == "2026-05-20"
    assert fields["berlaku_sampai"].field_value == "2026-05-10"
    assert fields["berlaku_sampai"].status == "perlu_verifikasi"

    # Scanned certificate numeric/amount field with conf < 0.90 triggers double-read; disagreement flags review
    scan_text = (
        "SERTIFIKAT ASURANSI PENGANGKUTAN\n"
        "MARINE CARGO INSURANCE\n"
        "Policy No : POL-2026-8841\n"
        "Date of Issue : 01-03-2026\n"
        "Insurer : PT Asuransi Nusantara\n"
        "Insured : PT Kopi Jaya\n"
        "Sum Insured : USD 125000.00"
    )
    scan_lines = [
        ("SERTIFIKAT ASURANSI PENGANGKUTAN", 0.97),
        ("MARINE CARGO INSURANCE", 0.97),
        ("Policy No : POL-2026-8841", 0.96),
        ("Date of Issue : 01-03-2026", 0.96),
        ("Insurer : PT Asuransi Nusantara", 0.96),
        ("Insured : PT Kopi Jaya", 0.96),
        ("Sum Insured : USD 125000.00", 0.86),
    ]
    scan_words = _words_from_lines(scan_lines)
    dummy_img = np.full((260, 640, 3), 255, dtype=np.uint8)
    with patch("app.certificate_fields.reocr_field_crop", return_value=("USD 12500.00", 0.89)), patch(
        "app.extractors.reocr_field_crop", return_value=("USD 12500.00", 0.89)
    ):
        scan_fields = {
            f.field_name: f
            for f in extract_certificate_fields(scan_words, scan_text, page_num=1, page_image=dummy_img)
        }
    assert scan_fields["nilai_pertanggungan"].status == "perlu_verifikasi"


def _seed_documents_for_loop(pg_db: DatabaseManager, tenant_id: str) -> dict[str, list[dict[str, str]]]:
    """Seed deterministic documents covering both train and golden_holdout splits."""
    train_docs: list[dict[str, str]] = []
    golden_docs: list[dict[str, str]] = []

    idx = 0
    while len(train_docs) < 3 or len(golden_docs) < 2:
        idx += 1
        doc_id = f"doc-{tenant_id}-{idx:03d}"
        split = deterministic_label_split(doc_id)
        if split == "train" and len(train_docs) >= 3:
            continue
        if split == "golden_holdout" and len(golden_docs) >= 2:
            continue

        ver_id = str(uuid.uuid4())
        page_id = str(uuid.uuid4())
        flagged_field_id = str(uuid.uuid4())
        auto_field_id = str(uuid.uuid4())
        is_npwp = (idx % 2 == 1)
        doc_type = "npwp" if is_npwp else "sertifikat"
        sens = "sensitive_pii" if is_npwp else "general"
        fname = f"berkas-{idx:03d}.pdf"

        with pg_db.app_session(
            user_id="seed-worker",
            tenant_id=tenant_id,
            allow_sensitive_pii=True,
            allow_confidential=True,
            is_ingest_worker=True,
        ) as s:
            s.execute(
                text(
                    """
                    INSERT INTO documents
                      (id, tenant_id, owner_id, filename, mime_type, doc_type, sensitivity, status, active_version_id, current_version_num)
                    VALUES
                      (:did, :tid, 'u-rev', :fn, 'application/pdf', :dt, :sens, 'needs_review', :vid, 1)
                    """
                ),
                {"did": doc_id, "tid": tenant_id, "fn": fname, "dt": doc_type, "sens": sens, "vid": ver_id},
            )
            s.execute(
                text(
                    """
                    INSERT INTO document_versions
                      (id, document_id, tenant_id, version_num, pipeline_version, storage_key, sha256_hash, file_size_bytes, page_count, status, published_at)
                    VALUES
                      (:vid, :did, :tid, 1, 'v2', :skey, :sha, 1024, 1, 'needs_review', now())
                    """
                ),
                {"vid": ver_id, "did": doc_id, "tid": tenant_id, "skey": f"{tenant_id}/{doc_id}/v1.enc", "sha": f"sha-{idx}"},
            )
            s.execute(
                text(
                    """
                    INSERT INTO document_pages
                      (id, document_id, version_id, tenant_id, page_num, extraction_method, page_doc_type, status, attempts, pipeline_version, processing_ms)
                    VALUES
                      (:pid, :did, :vid, :tid, 1, 'paddleocr_ppocrv5', :dt, 'completed', 1, 'v2', 210.0)
                    """
                ),
                {"pid": page_id, "did": doc_id, "vid": ver_id, "tid": tenant_id, "dt": doc_type},
            )
            # Flagged field (low confidence 0.76)
            s.execute(
                text(
                    """
                    INSERT INTO extracted_fields
                      (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num, bbox_json, evidence_snippet)
                    VALUES
                      (:fid, :did, :vid, :tid, true, :is_s, :fn, :fv, 'perlu_verifikasi', 0.76, 1, '[10,20,200,40]'::jsonb, :snip)
                    """
                ),
                {
                    "fid": flagged_field_id,
                    "did": doc_id,
                    "vid": ver_id,
                    "tid": tenant_id,
                    "is_s": is_npwp,
                    "fn": "nomor_npwp" if is_npwp else "nomor_sertifikat",
                    "fv": "01.234.567.8-091.000" if is_npwp else f"CERT-2026-{idx:04d}",
                    "snip": "NPWP : 01.234.567.8-091.000" if is_npwp else f"Nomor : CERT-2026-{idx:04d}",
                },
            )
            # Auto-accepted field (high confidence 0.94)
            s.execute(
                text(
                    """
                    INSERT INTO extracted_fields
                      (id, document_id, version_id, tenant_id, is_active, is_sensitive, field_name, field_value, status, confidence, page_num, bbox_json, evidence_snippet)
                    VALUES
                      (:fid, :did, :vid, :tid, true, :is_s, :fn, :fv, 'ditemukan', 0.94, 1, '[10,50,260,72]'::jsonb, :snip)
                    """
                ),
                {
                    "fid": auto_field_id,
                    "did": doc_id,
                    "vid": ver_id,
                    "tid": tenant_id,
                    "is_s": is_npwp,
                    "fn": "nama_wajib_pajak" if is_npwp else "penerbit",
                    "fv": "PT EKSPOR LESTARI" if is_npwp else "Lembaga Sertifikasi",
                    "snip": "Nama : PT EKSPOR LESTARI" if is_npwp else "Penerbit : Lembaga Sertifikasi",
                },
            )

        rec = {
            "doc_id": doc_id,
            "flagged_id": flagged_field_id,
            "auto_id": auto_field_id,
            "is_npwp": str(is_npwp),
        }
        if split == "train":
            train_docs.append(rec)
        else:
            golden_docs.append(rec)

    return {"train": train_docs, "golden": golden_docs}


def test_export_queues_labels_and_two_gate_automl_lifecycle(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "loop_priv")
    app = create_app(db=pg_db, store=store)
    client = TestClient(app)

    seeded = _seed_documents_for_loop(pg_db, "exim-demo")
    _seed_documents_for_loop(pg_db, "other-tenant")

    tok_masked = create_access_token(
        "u-staff",
        "exim-demo",
        "staff",
        ["doc:read", "pii:read_sensitive", "confidential:read"],
    )
    tok_reviewer = create_access_token(
        "u-rev",
        "exim-demo",
        "reviewer",
        ["doc:read", "doc:review", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"],
    )
    tok_other = create_access_token(
        "u-other",
        "other-tenant",
        "reviewer",
        ["doc:read", "doc:review", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"],
    )

    # 1. Document Export JSON & CSV with PII masking
    npwp_doc = next(d for d in (*seeded["train"], *seeded["golden"]) if d["is_npwp"] == "True")
    exp_json_masked = client.get(
        f"/api/v1/documents/{npwp_doc['doc_id']}/export?format=json",
        headers={"Authorization": f"Bearer {tok_masked}"},
    )
    assert exp_json_masked.status_code == 200
    assert "attachment" in exp_json_masked.headers["content-disposition"]
    body_json = exp_json_masked.json()
    npwp_f = next(f for f in body_json["fields"] if f["field_name"] == "nomor_npwp")
    assert "*" in (npwp_f["field_value"] or "") and "234" not in (npwp_f["field_value"] or "")

    exp_csv_unmasked = client.get(
        f"/api/v1/documents/{npwp_doc['doc_id']}/export?format=csv",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert exp_csv_unmasked.status_code == 200
    assert exp_csv_unmasked.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(exp_csv_unmasked.content.decode("utf-8-sig"))))
    assert rows[0] == ["section", "field_or_row", "value", "status", "confidence", "page_num", "bbox"]
    assert any(r[1] == "nomor_npwp" and r[2] == "01.234.567.8-091.000" for r in rows[1:])

    # 2. Officer Review Queue (flagged) & Spot Check Queue (spot_check)
    q_flagged = client.get("/api/v1/review/queue?mode=flagged", headers={"Authorization": f"Bearer {tok_masked}"})
    assert q_flagged.status_code == 200
    qf_data = q_flagged.json()
    assert qf_data["mode"] == "flagged"
    assert qf_data["total_open_flagged"] == 5
    assert qf_data["total_eligible_spot_check"] == 5
    # Verify PII masking inside queue for masked staff
    npwp_q_item = next(i for i in qf_data["items"] if i["field_name"] == "nomor_npwp")
    assert "*" in (npwp_q_item["field_value"] or "")
    assert "01.234.567.8-091.000" not in (npwp_q_item["evidence_snippet"] or "")

    q_spot = client.get("/api/v1/review/queue?mode=spot_check", headers={"Authorization": f"Bearer {tok_reviewer}"})
    assert q_spot.status_code == 200
    assert q_spot.json()["mode"] == "spot_check"
    assert len(q_spot.json()["items"]) == 5

    # 3. Officer reviews flagged items & Spot-Check confirms auto-accepted items -> writes training_labels
    # Train doc 0: flagged item corrected (conf=0.76, changed=True)
    r1 = client.patch(
        f"/api/v1/documents/{seeded['train'][0]['doc_id']}/review",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
        json={
            "target_type": "field",
            "target_id": seeded["train"][0]["flagged_id"],
            "new_value": "01.234.567.8-091.111" if seeded["train"][0]["is_npwp"] == "True" else "CERT-2026-9991",
            "reason": "Koreksi digit terakhir sesuai sumber",
            "is_audit_sample": False,
        },
    )
    assert r1.status_code == 200

    # Train doc 1: spot-check confirms auto-accepted field (conf=0.94, changed=False)
    r2 = client.patch(
        f"/api/v1/documents/{seeded['train'][1]['doc_id']}/review",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
        json={
            "target_type": "field",
            "target_id": seeded["train"][1]["auto_id"],
            "new_value": "PT EKSPOR LESTARI" if seeded["train"][1]["is_npwp"] == "True" else "Lembaga Sertifikasi",
            "reason": "Spot check cocok",
            "is_audit_sample": True,
        },
    )
    assert r2.status_code == 200

    # Golden holdout doc 0: spot-check confirms auto-accepted field (conf=0.94, changed=False)
    r3 = client.patch(
        f"/api/v1/documents/{seeded['golden'][0]['doc_id']}/review",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
        json={
            "target_type": "field",
            "target_id": seeded["golden"][0]["auto_id"],
            "new_value": "PT EKSPOR LESTARI" if seeded["golden"][0]["is_npwp"] == "True" else "Lembaga Sertifikasi",
            "reason": "Spot check golden holdout cocok",
            "is_audit_sample": True,
        },
    )
    assert r3.status_code == 200

    # Verify training_labels stores ONLY masked values and respects tenant RLS
    with pg_db.app_session(user_id="u-rev", tenant_id="exim-demo", allow_sensitive_pii=True, allow_confidential=True) as s:
        labels = s.execute(
            text("SELECT document_id, source, split, masked_new_value, value_changed FROM training_labels")
        ).all()
    assert len(labels) == 3
    assert sum(1 for row in labels if row.split == "train") == 2
    assert sum(1 for row in labels if row.split == "golden_holdout") == 1
    assert sum(1 for row in labels if row.source == "spot_check") == 2
    assert sum(1 for row in labels if row.source == "officer_review") == 1
    for row in labels:
        assert "01.234.567.8-091.111" not in (row.masked_new_value or "")

    # Tenant isolation check: other-tenant sees 0 labels from exim-demo
    ml_other = client.get("/api/v1/ml/overview", headers={"Authorization": f"Bearer {tok_other}"}).json()
    assert ml_other["label_store"]["total_labels"] == 0

    # 4. Ops Overview & ML Overview
    ops_resp = client.get("/api/v1/ops/overview", headers={"Authorization": f"Bearer {tok_reviewer}"})
    assert ops_resp.status_code == 200
    ops = ops_resp.json()
    assert ops["queue"]["total_documents"] == 5
    assert ops["review_metrics"]["audit_samples_checked"] == 2
    assert ops["review_metrics"]["audit_errors_found"] == 0
    assert ops["loop_status"]["label_store_count"] == 3
    assert ops["loop_status"]["golden_set_count"] == 1
    assert ops["hardware"]["offline_mode"] is True

    ml_resp = client.get("/api/v1/ml/overview", headers={"Authorization": f"Bearer {tok_reviewer}"})
    assert ml_resp.status_code == 200
    ml_before = ml_resp.json()
    assert len(ml_before["registry"]) == 1
    v1_id = ml_before["registry"][0]["id"]
    assert ml_before["registry"][0]["status"] == "live"

    # 5. AutoML Train -> creates candidate + runs Gate 1
    train_resp = client.post(
        "/api/v1/ml/train",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
        json={"trigger_reason": "manual"},
    )
    assert train_resp.status_code == 200
    train_body = train_resp.json()
    cand_id = train_body["candidate"]["id"]
    assert train_body["candidate"]["status"] == "candidate"
    assert train_body["candidate"]["golden_eval"]["passed"] is True
    assert train_body["candidate"]["golden_eval"]["wrong_values_passed"] == 0
    assert train_body["run"]["safeguard_passed"] is True

    # 6. Direct deploy BEFORE Gate 2 Shadow Run MUST be rejected (HTTP 409)
    premature_deploy = client.post(
        f"/api/v1/ml/versions/{cand_id}/deploy",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert premature_deploy.status_code == 409

    # A status change or cached summary alone does not prove a comparison was executed.
    with pg_db.owner_session() as osess:
        osess.execute(text("""
            UPDATE model_versions SET status='shadow', shadow_metrics_json='{"documents_compared": 1}'
            WHERE id=:id
        """), {"id": cand_id})
    h = {"Authorization": f"Bearer {tok_reviewer}"}
    overview = client.get("/api/v1/ml/overview", headers=h).json()
    assert not overview["shadow_summary"]["ready_to_promote"]
    assert client.post(f"/api/v1/ml/versions/{cand_id}/deploy", headers=h).status_code == 409

    # 7. Gate 2 Shadow Run -> non-destructive comparison without altering live documents/fields
    with pg_db.owner_session() as osess:
        before_statuses = osess.execute(
            text("SELECT id, status FROM documents WHERE tenant_id = 'exim-demo' ORDER BY id")
        ).all()

    shadow_resp = client.post(
        f"/api/v1/ml/versions/{cand_id}/shadow",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert shadow_resp.status_code == 200
    shadow_body = shadow_resp.json()
    assert shadow_body["version"]["status"] == "shadow"
    assert shadow_body["shadow_summary"]["documents_compared"] == 5
    assert shadow_body["shadow_summary"]["ready_to_promote"] is True

    with pg_db.owner_session() as osess:
        after_statuses = osess.execute(
            text("SELECT id, status FROM documents WHERE tenant_id = 'exim-demo' ORDER BY id")
        ).all()
    assert before_statuses == after_statuses

    # Live ingest hook appends a shadow comparison without failing
    record_shadow_comparison_for_document(
        pg_db,
        tenant_id="exim-demo",
        document_id=seeded["train"][0]["doc_id"],
        live_ms=195.0,
    )
    ml_during_shadow = client.get("/api/v1/ml/overview", headers={"Authorization": f"Bearer {tok_reviewer}"}).json()
    assert ml_during_shadow["shadow_summary"]["documents_compared"] == 6

    # 8. Model Owner Deploy -> promotes shadow version to live, archives v1
    deploy_resp = client.post(
        f"/api/v1/ml/versions/{cand_id}/deploy",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert deploy_resp.status_code == 200
    deploy_body = deploy_resp.json()
    assert deploy_body["deployed"]["id"] == cand_id
    assert deploy_body["deployed"]["status"] == "live"
    assert deploy_body["archived_version_id"] == v1_id

    # 9. One-Step Rollback -> restores v1 to live, marks candidate as rolled_back
    rb_resp = client.post("/api/v1/ml/rollback", headers={"Authorization": f"Bearer {tok_reviewer}"})
    assert rb_resp.status_code == 200
    rb_body = rb_resp.json()
    assert rb_body["restored"]["id"] == v1_id
    assert rb_body["restored"]["status"] == "live"
    assert rb_body["rolled_back_version_id"] == cand_id

    # 10. Gate 1 failure blocks Shadow Run (409) when golden_holdout has a wrong value passed
    bad_ver_id = str(uuid.uuid4())
    with pg_db.owner_session() as osess:
        osess.execute(
            text(
                """
                INSERT INTO model_versions
                  (id, version_tag, ocr_engine, precision, review_threshold, cascade_enabled,
                   status, created_by)
                VALUES
                  (:vid, 'bad-candidate-low-thr', 'ppocrv5_mobile', 'fp16', 0.50, true, 'candidate', 'u-rev')
                """
            ),
            {"vid": bad_ver_id},
        )
    # Record a changed golden holdout label with old_confidence=0.76 -> threshold 0.50 would wrongly auto-accept it!
    r_bad_golden = client.patch(
        f"/api/v1/documents/{seeded['golden'][1]['doc_id']}/review",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
        json={
            "target_type": "field",
            "target_id": seeded["golden"][1]["flagged_id"],
            "new_value": "CHANGED-VALUE-999",
            "reason": "Koreksi pada dokumen golden holdout",
            "is_audit_sample": False,
        },
    )
    assert r_bad_golden.status_code == 200

    eval_bad = client.post(
        f"/api/v1/ml/versions/{bad_ver_id}/evaluate",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert eval_bad.status_code == 200
    assert eval_bad.json()["golden_eval"]["passed"] is False
    assert eval_bad.json()["golden_eval"]["wrong_values_passed"] >= 1

    blocked_shadow = client.post(
        f"/api/v1/ml/versions/{bad_ver_id}/shadow",
        headers={"Authorization": f"Bearer {tok_reviewer}"},
    )
    assert blocked_shadow.status_code == 409


def test_worker_main_accepts_parallel_workers_flag() -> None:
    from app import worker_main

    with patch.object(worker_main, "_run_parallel_workers") as mocked_par:
        worker_main.main(["--worker-id", "w-test", "--workers", "4", "--once"])
    mocked_par.assert_called_once_with("w-test", 4, True, 0.5)
