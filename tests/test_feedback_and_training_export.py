"""TDD tests for 0003 migration (rag_feedback RLS + UU PDP cascade delete), POST /api/v1/feedback, and POST /api/v1/datasets/export."""

from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import create_app
from app.db import DatabaseManager
from app.inference import DeterministicTestLLMClient
from app.ingest_worker import IngestWorker
from app.security import EncryptedFileStore, create_access_token
from app.synthetic import (
    generate_blurry_glare_skewed_ktp_image,
    generate_confidential_policy_pdf,
    generate_digital_certificate_pdf,
)


def _tokens() -> dict[str, str]:
    return {
        "admin": create_access_token(
            "u-admin",
            "exim-a",
            "admin",
            [
                "doc:upload",
                "doc:read",
                "doc:review",
                "doc:delete",
                "search:query",
                "pii:read_sensitive",
                "pii:read_unmasked",
                "confidential:read",
                "dataset:export",
                "eval:run",
            ],
        ),
        "curator_masked": create_access_token(
            "u-curator-masked",
            "exim-a",
            "curator",
            ["doc:read", "search:query", "confidential:read", "pii:read_sensitive", "dataset:export"],
        ),
        "staff_general": create_access_token(
            "u-staff",
            "exim-a",
            "staff",
            ["doc:read", "search:query", "dataset:export"],
        ),
        "other_tenant": create_access_token(
            "u-other",
            "exim-b",
            "admin",
            ["doc:read", "search:query", "confidential:read", "pii:read_sensitive", "dataset:export"],
        ),
    }


def test_feedback_inherits_sensitivity_enforces_rls_and_cascades_on_document_delete(
    pg_db: DatabaseManager, tmp_path: Path
) -> None:
    store = EncryptedFileStore(tmp_path / "private")
    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    client = TestClient(app)
    toks = _tokens()

    cert_pdf, _ = generate_digital_certificate_pdf(seed=31, cert_no="CERT/EXIM/031")
    conf_pdf, conf_truth = generate_confidential_policy_pdf(seed=32, workspace_label="EXIM-KREDIT")
    ktp_png, ktp_truth = generate_blurry_glare_skewed_ktp_image(seed=33, blurry=False, glare=False, skew_deg=0.0)

    up = client.post(
        "/api/v1/documents/batch",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        files=[
            ("files", ("cert.pdf", cert_pdf, "application/pdf")),
            ("files", ("sop_conf.pdf", conf_pdf, "application/pdf")),
            ("files", ("ktp.png", ktp_png, "image/png")),
        ],
    )
    assert up.status_code == 202
    docs = {d["filename"]: d["document_id"] for d in up.json()["documents"]}

    worker = IngestWorker(db=pg_db, store=store, worker_id="w-fb")
    while worker.process_next_job():
        pass

    # Query confidential SOP as admin to obtain real chunk evidence_ids
    q_conf = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"question": conf_truth["test_question"], "document_id": docs["sop_conf.pdf"]},
    )
    assert q_conf.status_code == 200
    conf_eid = q_conf.json()["citations"][0]["evidence_id"]

    # Query public certificate to obtain general chunk evidence_ids
    q_cert = client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"question": "Berapa bulan siklus audit pengawasan untuk sertifikat CERT/EXIM/031?", "document_id": docs["cert.pdf"]},
    )
    assert q_cert.status_code == 200
    cert_eid = q_cert.json()["citations"][0]["evidence_id"]

    # Submit feedback on confidential doc (embeds a fake 16-digit NIK -> auto-escalates sensitivity to sensitive_pii!)
    fb_conf = client.post(
        "/api/v1/feedback",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={
            "question": conf_truth["test_question"],
            "system_answer": q_conf.json()["answer"],
            "verdict": "corrected",
            "corrected_answer": "Wajib dilaporkan maksimal 4 jam sesuai SOP NIK 3171011508900001.",
            "verified_chunk_ids": [conf_eid],
            "rejected_chunk_ids": [cert_eid],
            "notes": "Verified by Eximbank compliance",
        },
    )
    assert fb_conf.status_code == 201, fb_conf.text
    assert fb_conf.json()["sensitivity"] == "sensitive_pii"

    # Submit feedback on general certificate
    fb_gen = client.post(
        "/api/v1/feedback",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={
            "question": "Berapa bulan siklus audit pengawasan untuk sertifikat CERT/EXIM/031?",
            "system_answer": q_cert.json()["answer"],
            "verdict": "approved",
            "verified_chunk_ids": [cert_eid],
            "rejected_chunk_ids": [],
        },
    )
    assert fb_gen.status_code == 201
    assert fb_gen.json()["sensitivity"] == "general"

    # Staff WITHOUT confidential:read only sees the 1 general feedback record via RLS!
    exp_staff = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['staff_general']}"},
        json={"format": "ragas_eval", "redact_pii": True},
    )
    assert exp_staff.status_code == 200
    assert exp_staff.json()["count"] == 1

    # Other tenant sees ZERO records
    exp_other = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['other_tenant']}"},
        json={"format": "ragas_eval", "redact_pii": True},
    )
    assert exp_other.status_code == 200
    assert exp_other.json()["count"] == 0

    # Curator WITH confidential:read sees BOTH records, and redact_pii=True masks the 16-digit NIK
    exp_triplets = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['curator_masked']}"},
        json={"format": "embedding_triplets", "redact_pii": True},
    )
    assert exp_triplets.status_code == 200
    assert exp_triplets.json()["count"] >= 1
    serialized_triplets = str(exp_triplets.json()["records"])
    assert "3171011508900001" not in serialized_triplets

    exp_sft = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['curator_masked']}"},
        json={"format": "sft_qwen", "redact_pii": True},
    )
    assert exp_sft.status_code == 200
    assert exp_sft.json()["count"] == 2
    assert "3171011508900001" not in str(exp_sft.json()["records"])

    # Review a certificate field and a KTP NIK field, then test ocr_crops PII safety rules
    cert_detail = client.get(
        f"/api/v1/documents/{docs['cert.pdf']}",
        headers={"Authorization": f"Bearer {toks['admin']}"},
    ).json()
    ktp_detail = client.get(
        f"/api/v1/documents/{docs['ktp.png']}",
        headers={"Authorization": f"Bearer {toks['admin']}"},
    ).json()
    cert_no_field = next(f for f in cert_detail["fields"] if f["field_name"] == "nomor_sertifikat")
    ktp_nik_field = next(f for f in ktp_detail["fields"] if f["field_name"] == "nik")

    client.patch(
        f"/api/v1/documents/{docs['cert.pdf']}/review",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"target_type": "field", "target_id": cert_no_field["id"], "new_value": "CERT/EXIM/031", "reason": "Confirmed"},
    )
    client.patch(
        f"/api/v1/documents/{docs['ktp.png']}/review",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"target_type": "field", "target_id": ktp_nik_field["id"], "new_value": ktp_truth["nik"], "reason": "Confirmed KTP"},
    )

    # ocr_crops with redact_pii=True MUST exclude sensitive KTP fields (never pairing masked **** label with raw pixels)
    crops_redacted = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"format": "ocr_crops", "redact_pii": True},
    )
    assert crops_redacted.status_code == 200
    for rec in crops_redacted.json()["records"]:
        assert rec["is_sensitive"] is False
        assert rec["field_name"] != "nik"

    # ocr_crops with redact_pii=False rejected (403) without pii:read_unmasked
    crops_denied = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['curator_masked']}"},
        json={"format": "ocr_crops", "redact_pii": False},
    )
    assert crops_denied.status_code == 403

    # ocr_crops with redact_pii=False succeeds for admin with pii:read_unmasked and returns unmasked ground_truth_text + PNG crop
    crops_full = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"format": "ocr_crops", "redact_pii": False},
    )
    assert crops_full.status_code == 200
    nik_crops = [r for r in crops_full.json()["records"] if r["field_name"] == "nik"]
    assert len(nik_crops) == 1
    assert nik_crops[0]["ground_truth_text"] == ktp_truth["nik"]
    assert base64.b64decode(nik_crops[0]["crop_png_base64"]).startswith(b"\x89PNG")

    # UU PDP Cascade Delete: deleting sop_conf.pdf MUST purge the confidential feedback referencing it!
    del_resp = client.delete(
        f"/api/v1/documents/{docs['sop_conf.pdf']}",
        headers={"Authorization": f"Bearer {toks['admin']}"},
    )
    assert del_resp.status_code == 200

    exp_after_del = client.post(
        "/api/v1/datasets/export",
        headers={"Authorization": f"Bearer {toks['admin']}"},
        json={"format": "ragas_eval", "redact_pii": True},
    )
    assert exp_after_del.status_code == 200
    assert exp_after_del.json()["count"] == 1
