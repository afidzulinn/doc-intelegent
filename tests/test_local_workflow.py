"""Local workspace, tenant policy isolation and transactional dispatch with synthetic documents."""
import io
from datetime import datetime

import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import ocr
from app.api import create_app
from app.config import settings
from app.document_reading import extract_generic_pairs
from app.ingest_worker import IngestWorker
from app.local_workspace import enable_workspace
from app.security import EncryptedFileStore, create_access_token


@pytest.fixture
def workspace(pg_db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workflow_enabled", True)
    monkeypatch.setattr(settings, "agentic_ocr_enabled", True)
    monkeypatch.setattr(settings, "agentic_ocr_mode", "assisted")
    store = EncryptedFileStore(tmp_path / "store")
    app = create_app(pg_db, store)
    enable_workspace(app, pg_db, "local", 8787, container=True)
    client = TestClient(app, base_url="http://127.0.0.1:8787")
    return client, IngestWorker(pg_db, store)


def enter(client):
    result = client.post("/api/v1/workspace/session", headers={
        "Origin": "http://127.0.0.1:8787", "Sec-Fetch-Site": "same-origin", "X-DocIntel-Workspace": "local"
    })
    assert result.status_code == 200
    client.headers["Authorization"] = "Bearer " + result.json()["access_token"]


def upload(client, worker):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 60), "Catatan rapat tim logistik untuk pengangkutan barang antarkota.")
        page.insert_text((50, 100), "Departemen: Operasi")
        doc = client.post("/api/v1/documents/batch", files={"files": ("test.pdf", pdf.tobytes(), "application/pdf")})
    assert doc.status_code == 202
    item = doc.json()["documents"][0]
    assert worker.process_next_job()
    return "/api/v1/documents/" + item["document_id"], item["version_id"]


def test_session_is_local_only_and_api_still_requires_token(workspace):
    client, _ = workspace
    path = "/api/v1/workspace/session"
    assert client.get("/api/v1/documents").status_code == 401
    assert client.post(path).status_code == 403
    for origin, host in [("https://example.org", "127.0.0.1:8787"), ("http://example.org", "example.org")]:
        resp = client.post(path, headers={"Origin": origin, "Host": host,
                           "Sec-Fetch-Site":"same-origin", "X-DocIntel-Workspace":"local"})
        assert resp.status_code == 403
    enter(client)
    profile = client.get("/api/v1/auth/me").json()
    assert profile["tenant_id"] == "local" and profile["role"] == "operator"
    assert not {"doc:delete", "docs:edit"}.intersection(profile["permissions"])


def test_recent_documents_distinguish_repeated_filenames(workspace):
    client, worker = workspace
    enter(client)
    first, _ = upload(client, worker)
    second, _ = upload(client, worker)
    rows = client.get("/api/v1/documents").json()["documents"]
    assert [row["document_id"] for row in rows] == [second.split("/")[-1], first.split("/")[-1]]
    assert rows[0]["filename"] == rows[1]["filename"]
    times = [datetime.fromisoformat(row["created_at"]) for row in rows]
    assert times[0] > times[1] and times[0].tzinfo is not None


def test_rules_enrichment_release_and_tenant_boundaries(workspace):
    client, worker = workspace
    enter(client)
    rule = "/api/v1/workflow/rules/dokumen_umum"
    outbox = "/api/v1/workflow/outbox"
    assert client.put(rule, json={"manual":True, "required_labels":["Departemen"],
                                 "team":"Operasi", "queue":"operasi"}).status_code == 200
    doc, vid = upload(client, worker)
    run = client.get(doc + "/workflow").json()["run"]
    assert run["resolution"] == "pending" and run["reasons"] == ["manual"]
    assert run["pages"][0]["lane"] == "text" and run["pages"][0]["layout"]
    assert run["rule_revision"] == 1 and run["mode"] == "assisted"
    assert run["team"] == "Operasi" and run["pairs"] == 1
    assert client.get(outbox).json()["items"] == []
    assert client.get(doc + "/export").status_code == 409
    assert client.post(doc + "/workflow/stale/approve").status_code == 409
    approve = doc + "/workflow/" + vid + "/approve"
    assert client.post(approve).status_code == 200
    assert client.post(approve).status_code == 409
    worker.reprocess_version_idempotent(vid)
    assert len(client.get(outbox + "?queue=operasi").json()["items"]) == 1
    assert client.get(outbox + "?queue=other").json()["items"] == []
    assert client.get(doc + "/export").json()["workflow"]["resolution"] == "reviewed"
    client.headers["Authorization"] = "Bearer " + create_access_token("other", "other", "operator", ["doc:read"])
    assert client.get(doc + "/workflow").status_code == 404
    assert client.get(outbox).json()["items"] == []
    assert client.get(rule).json()["revision"] == 0
    assert client.put(rule, json={}).status_code == 403


def test_automatic_release_and_missing_rule(workspace):
    client, worker = workspace
    enter(client)
    doc, vid = upload(client, worker)
    run = client.get(doc + "/workflow").json()["run"]
    assert run["resolution"] == "automatic" and run["dispatched_at"]
    assert run["team"] is None and run["team_status"] == "not_configured"
    path = "/api/v1/workflow/rules/dokumen_umum"
    assert client.put(path, json={"queue":"../invalid"}).status_code == 422
    assert client.put(path, json={"required_labels":["Kode proyek"]}).status_code == 200
    missing, other = upload(client, worker)
    assert client.get(missing + "/workflow").json()["run"]["blockers"] == ["required_labels"]
    assert client.post(missing + "/workflow/" + other + "/approve").status_code == 409
    assert client.get(missing + "/export?format=csv").status_code == 409
    assert [i["version_id"] for i in client.get("/api/v1/workflow/outbox").json()["items"]] == [vid]


def test_multipage_tiff_blank_second_page_holds_and_shows_correct_evidence(workspace, monkeypatch):
    client, worker = workspace
    enter(client)
    monkeypatch.setattr("app.ingest_worker.prepare_ocr_for_page", lambda *_: None)
    monkeypatch.setattr(ocr, "preprocess_document_image", lambda bgr: ocr.PreprocessResult(bgr))

    def fake_reader(bgr, **_):
        words = [] if bgr.shape[1] == 480 else [
            ocr.OCRWord(word, [i * 65, 12, i * 65 + 60, 35], 0.98)
            for i, word in enumerate("Catatan pengiriman untuk tim logistik hari ini".split())
        ]
        return words, ocr.PreprocessResult(bgr)

    monkeypatch.setattr(ocr, "run_paddle_ocr_on_image", fake_reader)
    frame1 = Image.new("RGB", (640, 440), "white")
    frame2 = Image.new("RGB", (480, 680), "white")
    payload = io.BytesIO()
    frame1.save(payload, format="TIFF", compression="tiff_lzw", save_all=True, append_images=[frame2])
    response = client.post("/api/v1/documents/batch", files={"files": ("sample.tif", payload.getvalue(), "image/tiff")})
    assert response.status_code == 202
    info = response.json()["documents"][0]
    assert info["page_count"] == 2
    assert worker.process_next_job()
    doc = "/api/v1/documents/" + info["document_id"]
    run = client.get(doc + "/workflow").json()["run"]
    assert [(p["number"], p["words"]) for p in run["pages"]] == [(1, 7), (2, 0)]
    assert run["resolution"] == "pending"
    assert "empty_page" in run["reasons"] or "empty_page" in run["blockers"]
    assert client.get(doc + "/export").status_code == 409
    for n, frame in enumerate((frame1, frame2), 1):
        for view in ("preview", "reading-image"):
            response = client.get(f"{doc}/pages/{n}/{view}")
            assert response.status_code == 200
            with Image.open(io.BytesIO(response.content)) as rendered:
                assert rendered.size == frame.size
    assert client.get(doc + "/pages/3/preview").status_code == 404
    assert client.get(doc + "/pages/2/preview", params={"version_id": info["version_id"]}).status_code == 200
    assert client.get(doc + "/pages/2/preview", params={"version_id": "stale"}).status_code == 409
    source = doc + "/pages/2/reading-image"
    assert client.get(source, params={"version_id": info["version_id"]}).status_code == 200
    assert client.get(source, params={"version_id": "stale"}).status_code == 409


def test_rejection_withdraws_handoff_and_blocks_approval(workspace):
    client, worker = workspace
    enter(client)
    doc, vid = upload(client, worker)
    assert client.get(doc + "/export?version_id=other").status_code == 409
    assert client.get(doc + "/export?version_id=" + vid).status_code == 200
    run_id = client.get(doc + "/agent-runs").json()["runs"][0]["run_id"]
    res = client.post("/api/v1/agent-runs/" + run_id + "/review", json={"action": "request_copy"})
    assert res.status_code == 200
    run = client.get(doc + "/workflow").json()["run"]
    assert run["resolution"] == "pending" and run["blockers"] == ["source_rejected"]
    assert client.get("/api/v1/workflow/outbox").json()["items"] == []
    assert client.get(doc + "/export").status_code == 409
    assert client.post(doc + "/workflow/" + vid + "/approve").status_code == 409


def test_concurrent_rule_updates_do_not_overwrite_and_existing_runs_keep_policy(workspace):
    client, worker = workspace
    enter(client)
    path = "/api/v1/workflow/rules/dokumen_umum?expected_revision="
    assert client.put(path + "0", json={"queue": "awal"}).status_code == 200
    doc, _ = upload(client, worker)
    assert client.put(path + "1", json={"queue": "baru"}).status_code == 200
    assert client.put(path + "1", json={"queue": "usang"}).status_code == 409
    assert client.put(path + "0", json={}).status_code == 409
    assert client.get(doc + "/workflow").json()["run"]["queue"] == "awal"
    assert client.get("/api/v1/workflow/rules/dokumen_umum").json()["policy"]["queue"] == "baru"


def test_new_region_and_replacement_revoke_export_until_next_decision(workspace):
    client, worker = workspace
    enter(client)
    doc, vid = upload(client, worker)
    patch = {"page_num": 1, "bbox": [0.19, 0.10, 0.30, 0.13], "value": "Operasi", "label": "Unit"}
    assert client.post(doc + "/regions", json=patch).status_code == 200
    assert client.get(doc + "/workflow").json()["run"]["resolution"] == "pending"
    assert client.get("/api/v1/workflow/outbox").json()["items"] == []
    assert client.get(doc + "/export").status_code == 409
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 65), "Dokumen uji untuk pembacaan antrean pada versi berikutnya.")
        new = client.post(doc + "/versions", files={"file": ("update.pdf", pdf.tobytes(), "application/pdf")})
    assert new.status_code == 202
    # The page endpoint intentionally hides inactive pages behind a 404.
    assert client.post(doc + "/regions", json=patch).status_code == 404
    review = {"target_type": "doc_type", "target_id": doc.split("/")[-1], "new_value": "dokumen_umum"}
    assert client.patch(doc + "/review", json=review).status_code == 409
    assert client.post(doc + "/workflow/" + vid + "/approve").status_code == 409
    assert client.get(doc + "/workflow").json() == {"status": "queued", "run": None}
    assert worker.process_next_job()
    assert client.get(doc + "/workflow").json()["run"]["version_id"] == new.json()["version_id"]
    assert client.get(doc + "/export?version_id=" + vid).status_code == 409


def test_generic_labels_are_not_silently_truncated():
    assert len(extract_generic_pairs("\n".join(f"Item {i}: value" for i in range(65)))) == 65
