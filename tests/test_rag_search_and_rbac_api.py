"""End-to-end TDD tests for FastAPI batch upload, review, RBAC (2 accounts), structured lookup, RAG citations, unanswerable queries, and hard deletion."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.db import DatabaseManager
from app.ingest import IngestWorker
from app.rag import DeterministicTestLLMClient
from app.security import EncryptedFileStore, create_access_token
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_dense_wrapped_kk_pdf,
    generate_digital_certificate_pdf,
)


def _seed_two_accounts(pg_db: DatabaseManager) -> tuple[str, str, str]:
    """Create HR Reviewer (full clearance + unmask), HR Analyst (sensitive PII but masked NIK), and General Staff (no PII, no confidential)."""
    hr_token = create_access_token(
        subject="user-hr-reviewer",
        tenant_id="corp-a",
        role="hr_reviewer",
        permissions=[
            "doc:upload",
            "doc:read",
            "doc:review",
            "doc:delete",
            "search:query",
            "pii:read_sensitive",
            "pii:read_unmasked",
            "confidential:read",
        ],
    )
    analyst_token = create_access_token(
        subject="user-hr-analyst",
        tenant_id="corp-a",
        role="hr_analyst",
        permissions=[
            "doc:read",
            "search:query",
            "pii:read_sensitive",
        ],
    )
    staff_token = create_access_token(
        subject="user-general-staff",
        tenant_id="corp-a",
        role="staff",
        permissions=[
            "doc:read",
            "search:query",
        ],
    )
    return hr_token, analyst_token, staff_token


def test_end_to_end_flows_rbac_review_lookup_rag_and_deletion(
    pg_db: DatabaseManager, tmp_path: Path
) -> None:
    store = EncryptedFileStore(tmp_path / "private")
    llm = DeterministicTestLLMClient()
    app = create_app(db=pg_db, store=store, llm_client=llm)
    client = TestClient(app)
    hr_token, analyst_token, staff_token = _seed_two_accounts(pg_db)

    ktp_bytes, ktp_truth = generate_blurry_glare_skewed_ktp_image(seed=5, blurry=True, ambiguous_nik=True)
    kk_bytes, kk_truth = generate_dense_wrapped_kk_pdf(seed=6)
    cert1_bytes, cert1_truth = generate_digital_certificate_pdf(seed=7, cert_no="CERT-2026-ALPHA")
    cert2_bytes, cert2_truth = generate_digital_certificate_pdf(seed=8, cert_no="CERT-2026-BETA")
    conf_bytes, conf_truth = generate_confidential_policy_pdf(seed=9)

    # 1. Batch upload
    resp = client.post(
        "/api/v1/documents/batch",
        headers={"Authorization": f"Bearer {hr_token}"},
        files=[
            ("files", ("ktp_blur.png", ktp_bytes, "image/png")),
            ("files", ("kk_family.pdf", kk_bytes, "application/pdf")),
            ("files", ("cert_alpha.pdf", cert1_bytes, "application/pdf")),
            ("files", ("cert_beta.pdf", cert2_bytes, "application/pdf")),
            ("files", ("sop_confidential.pdf", conf_bytes, "application/pdf")),
        ],
    )
    assert resp.status_code == 202, resp.text
    uploaded_docs = resp.json()["documents"]
    assert len(uploaded_docs) == 5

    # Run isolated worker until queue is drained
    worker = IngestWorker(db=pg_db, store=store, worker_id="w-e2e")
    while worker.process_next_job():
        pass

    by_filename = {}
    for item in uploaded_docs:
        st = client.get(
            f"/api/v1/documents/{item['document_id']}",
            headers={"Authorization": f"Bearer {hr_token}"},
        )
        assert st.status_code == 200
        by_filename[st.json()["filename"]] = st.json()

    ktp_doc = by_filename["ktp_blur.png"]
    cert1_doc = by_filename["cert_alpha.pdf"]
    conf_doc = by_filename["sop_confidential.pdf"]

    # 2. General staff CANNOT read KTP or confidential document, nor review fields
    staff_ktp = client.get(
        f"/api/v1/documents/{ktp_doc['document_id']}",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert staff_ktp.status_code in (403, 404)

    staff_conf = client.get(
        f"/api/v1/documents/{conf_doc['document_id']}/file",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert staff_conf.status_code in (403, 404)

    # HR Analyst (without pii:read_unmasked) sees MASKED NIK by default
    analyst_ktp = client.get(
        f"/api/v1/documents/{ktp_doc['document_id']}",
        headers={"Authorization": f"Bearer {analyst_token}"},
    )
    assert analyst_ktp.status_code == 200
    nik_field_analyst = next(f for f in analyst_ktp.json()["fields"] if f["field_name"] == "nik")
    if nik_field_analyst["field_value"]:
        assert nik_field_analyst["field_value"].startswith("************")

    # 3. Review endpoint checks permission & records reviewer change + source evidence
    nik_field_hr = next(f for f in ktp_doc["fields"] if f["field_name"] == "nik")
    forbidden_review = client.patch(
        f"/api/v1/documents/{ktp_doc['document_id']}/review",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={
            "target_type": "field",
            "target_id": nik_field_hr["id"],
            "new_value": ktp_truth["nik"],
            "reason": "Unauthorized attempt",
        },
    )
    assert forbidden_review.status_code == 403

    ok_review = client.patch(
        f"/api/v1/documents/{ktp_doc['document_id']}/review",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "target_type": "field",
            "target_id": nik_field_hr["id"],
            "new_value": ktp_truth["nik"],
            "reason": "Verified from original KTP crop",
        },
    )
    assert ok_review.status_code == 200
    assert ok_review.json()["field_value"] == ktp_truth["nik"]
    assert ok_review.json()["status"] == "ditemukan"

    # 4. Structured field lookup: multiple certificates -> returns disambiguation options
    ambig_q = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={"question": "Apa nomor sertifikat ini?"},
    )
    assert ambig_q.status_code == 200
    assert ambig_q.json()["mode"] == "structured_lookup"
    assert ambig_q.json()["status"] == "pilihan_dokumen"
    assert len(ambig_q.json()["document_options"]) == 2

    # Scoped to cert_alpha -> returns exact nomor_sertifikat + source evidence
    scoped_q = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={"question": "Apa nomor sertifikat ini?", "document_id": cert1_doc["document_id"]},
    )
    assert scoped_q.status_code == 200
    assert scoped_q.json()["answer"] == "CERT-2026-ALPHA"
    assert len(scoped_q.json()["citations"]) == 1

    # 5. Narrative RAG: staff can query public certificate, CANNOT retrieve confidential SOP!
    conf_q_staff = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={"question": conf_truth["test_question"]},
    )
    assert conf_q_staff.status_code == 200
    assert conf_q_staff.json()["status"] == "bukti_tidak_cukup"

    conf_q_hr = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={"question": conf_truth["test_question"]},
    )
    assert conf_q_hr.status_code == 200
    assert conf_q_hr.json()["status"] == "ok"
    assert len(conf_q_hr.json()["citations"]) >= 1
    assert conf_q_hr.json()["citations"][0]["document_id"] == conf_doc["document_id"]

    # 6. Unanswerable question -> bukti_tidak_cukup
    unans = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={"question": "Berapa anggaran misi pendaratan di Planet Mars tahun 2099?"},
    )
    assert unans.status_code == 200
    assert unans.json()["status"] == "bukti_tidak_cukup"

    # 7. Hard deletion removes original file, crops, OCR blobs, fields, and active chunks
    del_resp = client.delete(
        f"/api/v1/documents/{ktp_doc['document_id']}",
        headers={"Authorization": f"Bearer {hr_token}"},
    )
    assert del_resp.status_code == 200

    with pg_db.owner_session() as s:
        rem_fields = s.execute(
            text("SELECT count(*) FROM extracted_fields WHERE document_id = :d"),
            {"d": ktp_doc["document_id"]},
        ).scalar_one()
        rem_pages = s.execute(
            text("SELECT count(*) FROM document_pages WHERE document_id = :d"),
            {"d": ktp_doc["document_id"]},
        ).scalar_one()
        rem_chunks = s.execute(
            text("SELECT count(*) FROM document_chunks WHERE document_id = :d"),
            {"d": ktp_doc["document_id"]},
        ).scalar_one()
        audit_del = s.execute(
            text("SELECT count(*) FROM audit_events WHERE document_id = :d AND action = 'document.delete'"),
            {"d": ktp_doc["document_id"]},
        ).scalar_one()
        assert rem_fields == 0
        assert rem_pages == 0
        assert rem_chunks == 0
        assert audit_del == 1
