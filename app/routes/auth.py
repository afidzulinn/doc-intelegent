"""Bearer authentication and tenant-scoped access revocation."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from app import api_reference
from app.accounts import authenticate_account, resolve_username
from app.db import DatabaseManager
from app.routes.dependencies import Database
from app.routes.schemas import LoginRequest, RevokeAccessRequest
from app.security import Principal, create_access_token, decode_access_token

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


@router.post("/auth/login", **api_reference.LOGIN)
def login(req: LoginRequest, db_mgr: Database) -> dict[str, Any]:
    principal = authenticate_account(db_mgr, req.username, req.password)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Kredensial salah")
    tok = create_access_token(
        principal.user_id, principal.tenant_id, principal.role, list(principal.permissions)
    )
    return {"access_token": tok, "token_type": "bearer"}


@router.get("/auth/me", **api_reference.AUTH_ME)
def get_me(principal: CurrentPrincipal, db_mgr: Database) -> dict[str, Any]:
    # "evaluator" is kept as the name of the full-access view so existing clients keep working
    view_mode = "evaluator" if principal.has_permission("doc:review") else "client"
    allowed_pages = ["ringkasan", "dokumen", "tinjauan", "siklus", "alur"]
    return {
        "user_id": principal.user_id,
        "username": resolve_username(db_mgr, principal.user_id) or principal.user_id,
        "tenant_id": principal.tenant_id,
        "role": principal.role,
        "permissions": sorted(principal.permissions),
        "view_mode": view_mode,
        "allowed_pages": allowed_pages,
    }


@router.post("/admin/revoke-access", **api_reference.REVOKE)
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
