"""Bearer authentication and tenant-scoped access revocation."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from app.db import DatabaseManager
from app.routes.dependencies import Database
from app.routes.schemas import LoginRequest, RevokeAccessRequest
from app.security import Principal, create_access_token, decode_access_token, verify_password

router = APIRouter()
bearer_scheme = HTTPBearer(auto_error=False)


def current_permissions(db_mgr: DatabaseManager, principal: Principal) -> Principal:
    with db_mgr.app_session(user_id=principal.user_id, tenant_id=principal.tenant_id) as session:
        revoked = set(session.execute(
            text("SELECT permission FROM access_revocations WHERE user_id = :uid"),
            {"uid": principal.user_id},
        ).scalars())
    if "" in revoked:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Akses akun telah dicabut")
    return Principal(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        role=principal.role,
        permissions=principal.permissions - revoked,
    )

def get_current_principal(
    db_mgr: Database,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token Bearer diperlukan")
    try:
        principal = decode_access_token(creds.credentials)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    return current_permissions(db_mgr, principal)

def require_perm(principal: Principal, perm: str) -> None:
    if not principal.has_permission(perm):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Izin '{perm}' diperlukan")


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


@router.post("/auth/login")
def login(req: LoginRequest, db_mgr: Database) -> dict[str, Any]:
    with db_mgr.owner_session() as s:
        user = s.execute(
            text("SELECT id, password_hash, tenant_id, role, permissions FROM users WHERE username = :u"),
            {"u": req.username},
        ).one_or_none()
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Kredensial salah")
    perms = list(user.permissions) if isinstance(user.permissions, list) else json.loads(user.permissions)
    tok = create_access_token(user.id, user.tenant_id, user.role, perms)
    return {"access_token": tok, "token_type": "bearer"}


@router.post("/admin/revoke-access")
def revoke_user_access(
    db_mgr: Database,
    req: RevokeAccessRequest,
    principal: CurrentPrincipal,
) -> dict[str, Any]:
    require_perm(principal, "doc:delete")
    permissions = [""] if req.revoked_permissions is None else [p for p in req.revoked_permissions if p]
    if permissions:
        with db_mgr.app_session(user_id=principal.user_id, tenant_id=principal.tenant_id) as session:
            session.execute(
                text("""
                    INSERT INTO access_revocations (tenant_id, user_id, permission)
                    VALUES (:tenant_id, :user_id, :permission)
                    ON CONFLICT DO NOTHING
                """),
                [
                    {"tenant_id": principal.tenant_id, "user_id": req.user_id, "permission": perm}
                    for perm in permissions
                ],
            )
    db_mgr.record_audit_event(
        actor_id=principal.user_id,
        action="access.revoke",
        tenant_id=principal.tenant_id,
        metadata={"target_user_id": req.user_id, "revoked_permissions": req.revoked_permissions},
    )
    return {"status": "revoked", "user_id": req.user_id}
