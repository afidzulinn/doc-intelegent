"""Create local accounts and grant documentation access as a database operator."""

from __future__ import annotations

import argparse
import json
import uuid
from getpass import getpass

from sqlalchemy import text

from app.accounts import DOCS_EDIT, DOCS_VIEW
from app.db import DatabaseManager
from app.security import hash_password

DOCS_ROLES = {"viewer": DOCS_VIEW, "editor": DOCS_EDIT}
API_PERMISSIONS = (
    "doc:upload", "doc:read", "doc:review", "doc:delete", "search:query",
    "pii:read_sensitive", "pii:read_unmasked", "confidential:read",
    "eval:run", "dataset:export",
)


def create_user(db: DatabaseManager, username: str, tenant_id: str, password: str, permissions: list[str]) -> str:
    if not username.strip() or not tenant_id.strip():
        raise ValueError("Username dan tenant wajib diisi.")
    if not 1 <= len(password.encode("utf-8")) <= 72:
        raise ValueError("Password harus berukuran 1–72 byte.")
    with db.owner_session() as session:
        user_id = session.execute(text("""
            INSERT INTO users (id, username, password_hash, tenant_id, role, permissions)
            VALUES (:id, :username, :password_hash, :tenant_id, 'local', CAST(:permissions AS jsonb))
            ON CONFLICT (username) DO NOTHING
            RETURNING id
        """), {
            "id": str(uuid.uuid4()), "username": username, "password_hash": hash_password(password),
            "tenant_id": tenant_id, "permissions": json.dumps(sorted(set(permissions))),
        }).scalar_one_or_none()
        if user_id is None:
            raise ValueError("Username sudah digunakan.")
    return user_id


def grant_docs(db: DatabaseManager, username: str, role: str) -> str:
    permission = DOCS_ROLES[role]
    with db.owner_session() as session:
        account = session.execute(
            text("SELECT id, tenant_id, permissions FROM users WHERE username = :username FOR UPDATE"),
            {"username": username},
        ).one_or_none()
        if account is None:
            raise ValueError("Akun tidak ditemukan.")
        revoked = session.execute(text("""
            SELECT 1 FROM access_revocations
            WHERE tenant_id = :tenant_id AND user_id = :id AND permission IN ('', :permission)
            LIMIT 1
        """), {"tenant_id": account.tenant_id, "id": account.id, "permission": permission}).scalar_one_or_none()
        if revoked is not None:
            raise ValueError("Akun atau izin tersebut tercatat telah dicabut.")

        permissions = account.permissions
        if isinstance(permissions, str):
            permissions = json.loads(permissions)
        session.execute(
            text("UPDATE users SET permissions = CAST(:permissions AS jsonb) WHERE id = :id"),
            {"id": account.id, "permissions": json.dumps(sorted(set(permissions) | {permission}))},
        )
    return account.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Buat akun lokal baru.")
    create.add_argument("username")
    create.add_argument("--tenant", required=True)
    create.add_argument("--docs-access", choices=DOCS_ROLES)
    create.add_argument("--permission", action="append", default=[], choices=API_PERMISSIONS)
    grant = commands.add_parser("grant-docs", help="Tambahkan akses dokumentasi ke akun yang sudah ada.")
    grant.add_argument("username")
    grant.add_argument("role", choices=DOCS_ROLES)
    args = parser.parse_args()
    db = DatabaseManager()

    try:
        if args.command == "create":
            password = getpass("Password akun: ")
            if password != getpass("Ulangi password: "):
                parser.error("Konfirmasi password berbeda.")
            permissions = list(args.permission)
            if args.docs_access:
                permissions.append(DOCS_ROLES[args.docs_access])
            user_id = create_user(db, args.username, args.tenant, password, permissions)
        else:
            user_id = grant_docs(db, args.username, args.role)
        print(f"{args.username} ({user_id})")
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        db.owner_engine.dispose()


if __name__ == "__main__":
    main()
