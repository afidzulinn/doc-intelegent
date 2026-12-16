"""Local desktop session for the explicitly loopback-bound launchers only."""
from __future__ import annotations

import secrets

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import text

from app.accounts import upsert_account
from app.db import DatabaseManager
from app.routes.auth import current_permissions
from app.security import Principal, create_access_token

# No access to account administration, deletion or Swagger editing.
WORKSPACE_PERMISSIONS = frozenset({
    "doc:read", "doc:upload", "doc:review",
    "pii:read_sensitive", "pii:read_unmasked", "confidential:read",
})


def enable_workspace(app: FastAPI, db: DatabaseManager, tenant: str, port: int, *, container: bool = False) -> None:
    """Register on local deployments only. External API clients still need a bearer token."""
    username = "operator-local"
    with db.owner_session() as session:
        existing = session.scalar(text("SELECT id FROM users WHERE username = :name"), {"name": username})
    if not existing:
        upsert_account(db, username=username, tenant_id=tenant, password=secrets.token_urlsafe(36),
                       role="operator", permissions=list(WORKSPACE_PERMISSIONS))
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if not container:
        hosts.update({"localhost:5173", "127.0.0.1:5173", f"[::1]:{port}"})

    @app.post("/api/v1/workspace/session", include_in_schema=False)
    def start(request: Request) -> dict:
        host = request.headers.get("host")
        if (host not in hosts or request.headers.get("origin") != f"http://{host}"
                or request.headers.get("sec-fetch-site") != "same-origin"
                or request.headers.get("x-docintel-workspace") != "local"
                or (not container and (not request.client or request.client.host not in {"127.0.0.1", "::1"}))):
            raise HTTPException(403, "Ruang kerja hanya tersedia pada alamat lokal.")
        with db.owner_session() as session:
            row = session.execute(text("""
                SELECT id, permissions FROM users
                WHERE tenant_id = :tenant AND username = :username AND role = 'operator'
            """), {"tenant": tenant, "username": username}).one_or_none()
        if not row:
            raise HTTPException(403, "Akun operator lokal tidak tersedia.")
        user = current_permissions(db, Principal(row.id, tenant, "operator", WORKSPACE_PERMISSIONS.intersection(row.permissions)))
        if not user.has_permission("doc:read"):
            raise HTTPException(403, "Akses ruang kerja dinonaktifkan.")
        return {"access_token": create_access_token(user.user_id, tenant, user.role, list(user.permissions)),
                "managed": not container}
