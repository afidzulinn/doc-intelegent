"""End-to-end TDD tests for FastAPI batch upload, review, RBAC (2 accounts), structured lookup, RAG citations, unanswerable queries, and hard deletion."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.db import DatabaseManager
from app.ingest import IngestService, IngestWorker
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
    nik_preview = f"/api/v1/documents/{ktp_doc['document_id']}/evidence/{nik_field_analyst['id']}"
    masked_preview = client.get(nik_preview, headers={"Authorization": f"Bearer {analyst_token}"})
    assert masked_preview.status_code == 200
    assert masked_preview.json()["crop_png_base64"] is None
    assert client.get(
        f"/api/v1/documents/{ktp_doc['document_id']}/file",
        headers={"Authorization": f"Bearer {analyst_token}"},
    ).status_code == 403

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


def test_canaries_and_revocation_across_workspaces_and_api_instances(
    pg_db: DatabaseManager, tmp_path: Path,
) -> None:
    store = EncryptedFileStore(tmp_path / "private")
    service = IngestService(pg_db, store)
    entered, resume = Event(), Event()

    class BlockingLLM(DeterministicTestLLMClient):
        def generate_grounded(self, question, context_blocks):
            entered.set()
            assert resume.wait(15)
            return super().generate_grounded(question, context_blocks)

    client = TestClient(create_app(pg_db, store, DeterministicTestLLMClient()))
    second = TestClient(create_app(pg_db, store, BlockingLLM()))
    docs = {}

    def auth(user: str, tenant: str, *permissions: str) -> dict[str, str]:
        token = create_access_token(
            subject=user, tenant_id=tenant, role="fixture",
            permissions=["doc:read", "search:query", "confidential:read", *permissions],
        )
        return {"Authorization": f"Bearer {token}"}

    viewer_a = auth("viewer", "corp-a")
    viewer_b = auth("viewer", "corp-b")
    admin = auth("admin", "corp-a", "doc:delete")
    for tenant, marker, hours in (("corp-a", "CANARY-ANGGREK", 4), ("corp-b", "CANARY-MELATI", 9)):
        cert, _ = generate_digital_certificate_pdf(cert_no=f"CERT-{marker}")
        policy, truth = generate_confidential_policy_pdf(workspace_label=marker, canary_code=marker, sla_hours=hours)
        docs[tenant] = {
            "cert": service.enqueue_upload("sertifikat.pdf", cert, tenant, "admin").document_id,
            "policy": service.enqueue_upload("kebijakan.pdf", policy, tenant, "admin").document_id,
            "question": truth["test_question"],
            "raw_policy": policy,
        }
    own = docs["corp-a"]
    other = docs["corp-b"]
    queued_path = f"/api/v1/documents/{own['policy']}/file"
    assert client.get(queued_path, headers=viewer_a).status_code == 404
    assert client.get(queued_path, headers=admin).status_code == 404

    worker = IngestWorker(pg_db, store, worker_id="revocation-test")
    while worker.process_next_job():
        pass

    def query(headers, question, document_id, retrieval_mode="hybrid", api=client):
        return api.post("/api/v1/query", headers=headers, json={
            "question": question, "document_id": document_id, "retrieval_mode": retrieval_mode,
        })

    policy_answer = query(viewer_a, own["question"], own["policy"]).json()
    assert policy_answer["status"] == "ok"
    assert all(cite["document_id"] == own["policy"] for cite in policy_answer["citations"])
    cite_id = policy_answer["citations"][0]["evidence_id"]
    cite_path = f"/api/v1/documents/{own['policy']}/evidence/{cite_id}"
    assert client.get(cite_path, headers=viewer_a).status_code == 200
    allowed_file = client.get(queued_path, headers=viewer_a)
    assert allowed_file.content == own["raw_policy"]
    assert allowed_file.headers["Cache-Control"] == "no-store"

    lookup = query(viewer_b, "Apa nomor sertifikat ini?", other["cert"]).json()
    assert lookup["answer"] == "CERT-CANARY-MELATI"
    other_field = lookup["citations"][0]["evidence_id"]
    assert client.get(f"/api/v1/documents/{other['cert']}/evidence/{other_field}", headers=viewer_a).status_code == 404
    assert client.get(f"/api/v1/documents/{other['cert']}/file", headers=viewer_a).status_code == 404
    denied_lookup = query(viewer_a, "Apa nomor sertifikat ini?", other["cert"]).json()
    assert denied_lookup["status"] == "bukti_tidak_cukup"
    assert denied_lookup["answer"] is None and denied_lookup["citations"] == []
    for mode in ("keyword", "dense", "hybrid"):
        denied = query(viewer_a, other["question"], other["policy"], retrieval_mode=mode).json()
        assert denied["status"] == "bukti_tidak_cukup"
        assert denied["answer"] is None and denied["citations"] == []
        assert denied["retrieved_count"] == 0

    limited = auth("limited", "corp-a")
    assert query(limited, own["question"], own["policy"]).json()["status"] == "ok"
    assert client.post("/api/v1/admin/revoke-access", headers=admin, json={
        "user_id": "limited", "revoked_permissions": ["confidential:read"],
    }).status_code == 200
    assert client.get(cite_path, headers=limited).status_code == 404
    assert query(limited, own["question"], own["policy"]).json()["status"] == "bukti_tidak_cukup"
    assert query(limited, "Apa nomor sertifikat ini?", own["cert"]).json()["status"] == "ok"

    service.enqueue_upload(
        "kebijakan.pdf", generate_confidential_policy_pdf(workspace_label="CANARY-ANGGREK")[0],
        "corp-a", "admin", replace_document_id=own["policy"],
    )
    # Exercise an already-running query for a separate ready document while a job is queued.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(query, viewer_a, "Berapa bulan siklus audit pengawasan?", own["cert"], "hybrid", second)
        try:
            assert entered.wait(15)
            revoke = client.post("/api/v1/admin/revoke-access", headers=admin, json={"user_id": "viewer"})
            assert revoke.status_code == 200
            assert client.get(queued_path, headers=viewer_a).status_code == 403
        finally:
            resume.set()
        assert pending.result(timeout=15).status_code == 403
    while worker.process_next_job():
        pass

    recreated = TestClient(create_app(pg_db, store, DeterministicTestLLMClient()))
    for path in (cite_path, queued_path, "/api/v1/documents"):
        assert recreated.get(path, headers=viewer_a).status_code == 403
    assert query(viewer_a, "Apa nomor sertifikat ini?", own["cert"], api=recreated).status_code == 403
    assert query(viewer_b, other["question"], other["policy"], api=recreated).json()["status"] == "ok"
