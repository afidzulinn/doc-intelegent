"""Swagger contract coverage and documentation access through normal endpoints."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.api import create_app
from app.db import DatabaseManager
from app.routes.swagger import SESSION_COOKIE
from app.security import EncryptedFileStore, create_access_token
from scripts.manage_users import create_user, grant_docs


def test_openapi_describes_every_application_operation(tmp_path: Path) -> None:
    schema = create_app(store=EncryptedFileStore(tmp_path)).openapi()
    expected = {
        ("/health", "get"): [],
        ("/api/v1/auth/login", "post"): [],
        ("/api/v1/system/config", "get"): [],
        ("/api/v1/system/config", "post"): [],
        ("/api/v1/auth/me", "get"): [],
        ("/api/v1/admin/revoke-access", "post"): ["doc:delete"],
        ("/api/v1/documents/batch", "post"): ["doc:upload"],
        ("/api/v1/documents/{document_id}/versions", "post"): ["doc:upload"],
        ("/api/v1/documents", "get"): ["doc:read"],
        ("/api/v1/document-types", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}", "delete"): ["doc:delete"],
        ("/api/v1/documents/{document_id}/export", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/evidence/{target_id}", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/file", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/pages/{page_num}/preview", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/review", "patch"): ["doc:review"],
        ("/api/v1/documents/{document_id}/flow", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/pages/{page_num}/reading-image", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/regions/read", "post"): ["doc:review"],
        ("/api/v1/documents/{document_id}/regions", "post"): ["doc:review"],
        ("/api/v1/lessons", "get"): ["doc:read"],
        ("/api/v1/lessons/{lesson_id}", "delete"): ["doc:review"],
        ("/api/v1/certificate-schemas", "get"): ["doc:read"],
        ("/api/v1/quality/fields", "get"): ["doc:read"],
        ("/api/v1/quality/evaluation", "get"): ["doc:read"],
        ("/api/v1/ops/overview", "get"): ["doc:read"],
        ("/api/v1/review/queue", "get"): ["doc:read"],
        ("/api/v1/ml/overview", "get"): ["doc:read"],
        ("/api/v1/ml/train", "post"): ["doc:review"],
        ("/api/v1/ml/versions/{version_id}/evaluate", "post"): ["doc:review"],
        ("/api/v1/ml/versions/{version_id}/shadow", "post"): ["doc:review"],
        ("/api/v1/ml/versions/{version_id}/deploy", "post"): ["doc:review"],
        ("/api/v1/ml/rollback", "post"): ["doc:review"],
        ("/api/v1/documents/{document_id}/agent-runs", "get"): ["doc:read"],
        ("/api/v1/agent-runs/{run_id}/candidates", "get"): [
            "doc:read", "doc:review", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"
        ],
        ("/api/v1/agent-runs/{run_id}/review", "post"): ["doc:review"],
        ("/api/v1/agent-capabilities", "get"): ["doc:read"],
        ("/api/v1/learning/strategy-performance", "get"): ["doc:review"],
        ("/api/v1/learning/calibration", "get"): ["doc:review"],
        ("/api/v1/jobs/{job_id}/cancel", "post"): ["doc:upload"],
        ("/api/v1/workflow/rules/{kind}", "get"): ["doc:read"],
        ("/api/v1/workflow/rules/{kind}", "put"): ["doc:review"],
        ("/api/v1/documents/{document_id}/workflow", "get"): ["doc:read"],
        ("/api/v1/documents/{document_id}/workflow/{version_id}/approve", "post"): ["doc:read", "doc:review"],
        ("/api/v1/documents/{document_id}/structured/{version_id}", "get"): [
            "doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read",
        ],
        ("/api/v1/documents/{document_id}/workflow/{version_id}/members/{member_id}", "patch"): [
            "doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read", "doc:review",
        ],
        ("/api/v1/workflow/outbox", "get"): ["doc:read"],
    }
    operations = {(path, method): operation for path, methods in schema["paths"].items() for method, operation in methods.items()}
    assert operations.keys() == expected.keys()
    for endpoint, operation in operations.items():
        assert operation["summary"] and operation["description"] and operation["tags"]
        assert operation["x-required-permissions"] == expected[endpoint]
        if expected[endpoint]:
            assert operation["security"]
            assert {"401", "403"} <= operation["responses"].keys()
    assert "multipart/form-data" in operations[("/api/v1/documents/batch", "post")]["requestBody"]["content"]
    download = operations[("/api/v1/documents/{document_id}/file", "get")]["responses"]["200"]
    assert download["content"]["application/pdf"]["schema"]["format"] == "binary"
    exports = operations[("/api/v1/documents/{document_id}/export", "get")]["responses"]["200"]["content"]
    assert {"application/json", "text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"} <= exports.keys()
    evidence_examples = operations[("/api/v1/documents/{document_id}/evidence/{target_id}", "get")]["responses"]["200"]["content"]["application/json"]["examples"]
    assert set(evidence_examples) == {"field"}


def test_swagger_auth_viewer_editor_logout_and_revocation(pg_db: DatabaseManager, tmp_path: Path) -> None:
    app = create_app(db=pg_db, store=EncryptedFileStore(tmp_path))
    password = "synthetic-docs-password"
    viewer_id = create_user(pg_db, "docs-viewer", "workspace-a", password, ["docs:view"])
    editor_id = create_user(pg_db, "docs-editor", "workspace-a", password, ["docs:view"])
    grant_docs(pg_db, "docs-editor", "editor")
    create_user(pg_db, "regular-user", "workspace-a", password, ["doc:read"])

    with TestClient(app, follow_redirects=False) as anonymous:
        assert anonymous.get("/health").status_code == 200
        redirect = anonymous.get("/docs")
        assert (redirect.status_code, redirect.headers["location"]) == (303, "/docs/login")
        assert anonymous.get("/docs/login").headers["Referrer-Policy"] == "same-origin"
        assert anonymous.get("/openapi.json").status_code == 401
        assert anonymous.get("/docs/assets/viewer.js").status_code == 401
        assert anonymous.get("/docs/editor/assets/editor.js").status_code == 401
        assert anonymous.get("/redoc").status_code == 404
        credentials = {"username": "docs-viewer", "password": password}
        assert anonymous.post("/docs/login", data=credentials, headers={"Origin": "https://other.invalid"}).status_code == 403
        assert anonymous.post("/docs/login", data={**credentials, "username": "regular-user"}).status_code == 403
        assert anonymous.post("/docs/login", data={**credentials, "password": "wrong"}).status_code == 401

    with TestClient(app, follow_redirects=False) as viewer, TestClient(app, follow_redirects=False) as editor:
        viewer_login = viewer.post(
            "/docs/login",
            data={"username": "docs-viewer", "password": password},
            headers={"Origin": "http://testserver"},
        )
        assert viewer_login.status_code == 303
        assert "httponly" in viewer_login.headers["set-cookie"].lower()
        assert "samesite=strict" in viewer_login.headers["set-cookie"].lower()
        assert 'data-interactive="false"' in viewer.get("/docs").text
        assert ">Swagger Editor</a>" not in viewer.get("/docs").text
        assert viewer.get("/openapi.json").status_code == 200
        assert viewer.get("/docs/assets/viewer.js").headers["Cache-Control"] == "no-store"
        assert viewer.get("/docs/editor").status_code == 403
        assert viewer.get("/docs/editor/assets/editor.js").status_code == 403
        assert viewer.get("/api/v1/documents").status_code == 401
        cookie_as_bearer = {"Authorization": f"Bearer {viewer.cookies[SESSION_COOKIE]}"}
        assert viewer.get("/api/v1/documents", headers=cookie_as_bearer).status_code == 401

        editor_login = editor.post("/docs/login", data={"username": "docs-editor", "password": password})
        assert editor_login.status_code == 303
        assert 'data-interactive="true"' in editor.get("/docs").text
        assert ">Swagger Editor</a>" in editor.get("/docs").text
        assert editor.get("/docs/editor").status_code == 200
        assert editor.get("/docs/editor/assets/editor.js").status_code == 200

        admin_token = create_access_token("admin", "workspace-a", "admin", ["doc:delete"])
        revoke = editor.post(
            "/api/v1/admin/revoke-access",
            json={"user_id": editor_id, "revoked_permissions": ["docs:edit"]},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert revoke.status_code == 200
        assert 'data-interactive="false"' in editor.get("/docs").text
        assert editor.get("/docs/editor").status_code == 403
        assert editor.get("/docs/editor/assets/editor.js").status_code == 403

        viewer_bearer = create_access_token(viewer_id, "workspace-a", "local", ["docs:view"])
        assert editor.get("/openapi.json", headers={"Authorization": f"Bearer {viewer_bearer}"}).status_code == 200
        assert viewer.post("/docs/logout").status_code == 303
        assert viewer.get("/openapi.json").status_code == 401
