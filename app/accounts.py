"""Authentication against the application's local account database."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import text

from app.db import DatabaseManager
from app.security import Principal, hash_password, verify_password

DOCS_VIEW = "docs:view"
DOCS_EDIT = "docs:edit"
DOCS_PERMISSIONS = frozenset({DOCS_VIEW, DOCS_EDIT})


def upsert_account(
    db: DatabaseManager,
    *,
    username: str,
    password: str,
    tenant_id: str,
    role: str,
    permissions: list[str],
) -> str:
    clean_perms = json.dumps(sorted(set(permissions)))
    pw_hash = hash_password(password)
    with db.owner_session() as session:
        user_id = session.execute(
            text(
                """
                INSERT INTO users (id, username, password_hash, tenant_id, role, permissions)
                VALUES (:id, :username, :pw_hash, :tenant_id, :role, CAST(:perms AS jsonb))
                ON CONFLICT (username) DO UPDATE
                SET password_hash = EXCLUDED.password_hash,
                    tenant_id = EXCLUDED.tenant_id,
                    role = EXCLUDED.role,
                    permissions = EXCLUDED.permissions
                RETURNING id
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "username": username,
                "pw_hash": pw_hash,
                "tenant_id": tenant_id,
                "role": role,
                "perms": clean_perms,
            },
        ).scalar_one()
    return str(user_id)


def resolve_username(db: DatabaseManager, user_id: str) -> str | None:
    with db.owner_session() as session:
        return session.execute(
            text("SELECT username FROM users WHERE id = :uid"),
            {"uid": user_id},
        ).scalar_one_or_none()


def authenticate_account(db: DatabaseManager, username: str, password: str) -> Principal | None:
    with db.owner_session() as session:
        account = session.execute(
            text("SELECT id, password_hash, tenant_id, role, permissions FROM users WHERE username = :username"),
            {"username": username},
        ).one_or_none()
    if account is None:
        return None
    try:
        authenticated = verify_password(password, account.password_hash)
    except ValueError:
        return None
    if not authenticated:
        return None
    permissions = account.permissions
    if isinstance(permissions, str):
        permissions = json.loads(permissions)
    return Principal(account.id, account.tenant_id, account.role, frozenset(permissions))
