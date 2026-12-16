"""Local workspace, tenant policy isolation and transactional dispatch with synthetic documents."""
import fitz
import pytest
from fastapi.testclient import TestClient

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


def test_generic_labels_are_not_silently_truncated():
    assert len(extract_generic_pairs("\n".join(f"Item {i}: value" for i in range(65)))) == 65
