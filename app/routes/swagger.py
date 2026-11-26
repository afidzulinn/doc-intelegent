"""Permission-gated Swagger documentation with a separate browser session."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.security.utils import get_authorization_scheme_param

from app.accounts import DOCS_EDIT, DOCS_PERMISSIONS, authenticate_account
from app.config import REPO_ROOT, settings
from app.db import DatabaseManager
from app.routes.auth import current_permissions
from app.routes.dependencies import Database
from app.security import Principal, create_access_token, decode_access_token
from app.swagger_pages import login_page, swagger_page

router = APIRouter(include_in_schema=False)
SESSION_COOKIE = "docintel_docs_session"
SESSION_AUDIENCE = "docintel-swagger"
PORTAL = REPO_ROOT / "swagger_portal"
PACKAGES = PORTAL / "node_modules"
EDITOR_DIST = PACKAGES / "swagger-editor" / "dist"
EDITOR_BUNDLE = EDITOR_DIST / "umd"
VIEWER_ASSETS = {
    "swagger-ui.css": PACKAGES / "swagger-ui-dist" / "swagger-ui.css",
    "swagger-ui-bundle.js": PACKAGES / "swagger-ui-dist" / "swagger-ui-bundle.js",
    "viewer.js": PORTAL / "viewer.js",
}
EDITOR_ASSETS = {
    "swagger-editor.css": EDITOR_DIST / "swagger-editor.css",
    "swagger-editor.js": EDITOR_BUNDLE / "swagger-editor.js",
    "react.production.min.js": PACKAGES / "react" / "umd" / "react.production.min.js",
    "react-dom.production.min.js": PACKAGES / "react-dom" / "umd" / "react-dom.production.min.js",
    "editor-compat.js": PORTAL / "editor-compat.js",
    "editor.js": PORTAL / "editor.js",
}


def docs_response_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; font-src 'self' data:; worker-src 'self' blob:; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    )


def _require_docs_access(principal: Principal) -> None:
    if DOCS_PERMISSIONS.isdisjoint(principal.permissions):
        raise HTTPException(status_code=403, detail="Akun belum memiliki izin dokumentasi Swagger")


def _require_editor_access(principal: Principal) -> None:
    if not principal.has_permission(DOCS_EDIT):
        raise HTTPException(status_code=403, detail="Izin docs:edit diperlukan untuk membuka Swagger Editor")


def _get_docs_principal(request: Request, db: Database) -> Principal:
    scheme, bearer = get_authorization_scheme_param(request.headers.get("Authorization"))
    token = bearer if scheme.lower() == "bearer" else request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Masuk ke dokumentasi Swagger terlebih dahulu")
    try:
        audience = None if scheme.lower() == "bearer" else SESSION_AUDIENCE
        principal = decode_access_token(token, audience=audience)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    principal = current_permissions(db, principal)
    _require_docs_access(principal)
    return principal


DocsPrincipal = Annotated[Principal, Depends(_get_docs_principal)]


def _check_form_origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    app_url = urlsplit(str(request.base_url))
    if origin is not None and origin != f"{app_url.scheme}://{app_url.netloc}":
        raise HTTPException(status_code=403, detail="Asal permintaan tidak diizinkan")


@router.get("/docs/login", response_class=HTMLResponse, name="docs_login")
def documentation_login(request: Request) -> HTMLResponse:
    return login_page(request)


@router.post("/docs/login", name="docs_sign_in")
def documentation_sign_in(
    request: Request,
    db_mgr: Database,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
) -> Response:
    _check_form_origin(request)
    principal = authenticate_account(db_mgr, username, password)
    if principal is None:
        return login_page(request, error="Username atau password salah.", status_code=401)
    try:
        principal = current_permissions(db_mgr, principal)
        _require_docs_access(principal)
    except HTTPException as exc:
        return login_page(request, error=str(exc.detail), status_code=exc.status_code)

    expires = min(settings.jwt_expire_minutes * 60, 3600)
    token = create_access_token(
        principal.user_id,
        principal.tenant_id,
        principal.role,
        list(principal.permissions & DOCS_PERMISSIONS),
        expires_seconds=expires,
        audience=SESSION_AUDIENCE,
    )
    response = RedirectResponse(request.url_for("docs_viewer").path, status_code=303)
    response.set_cookie(
        SESSION_COOKIE, token, max_age=expires, httponly=True,
        secure=request.url.scheme == "https", samesite="strict",
    )
    return response


@router.post("/docs/logout", name="docs_sign_out")
def documentation_sign_out(request: Request) -> Response:
    _check_form_origin(request)
    response = RedirectResponse(request.url_for("docs_login").path, status_code=303)
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=request.url.scheme == "https", samesite="strict")
    return response


def _documentation_page(request: Request, db: DatabaseManager, *, editor: bool) -> Response:
    try:
        principal = _get_docs_principal(request, db)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(request.url_for("docs_login").path, status_code=303)
        raise
    if editor:
        _require_editor_access(principal)
    return swagger_page(request, editor=editor, can_edit=principal.has_permission(DOCS_EDIT))


@router.get("/docs", name="docs_viewer")
def documentation_viewer(request: Request, db_mgr: Database) -> Response:
    return _documentation_page(request, db_mgr, editor=False)


@router.get("/docs/editor", name="docs_editor")
def documentation_editor(request: Request, db_mgr: Database) -> Response:
    return _documentation_page(request, db_mgr, editor=True)


@router.get("/openapi.json", name="docs_schema")
def documentation_schema(request: Request, principal: DocsPrincipal) -> dict:
    schema = request.app.openapi()
    root_path = request.scope.get("root_path", "").rstrip("/")
    if root_path:
        return {**schema, "servers": [{"url": root_path}, *schema.get("servers", [])]}
    return schema


def _asset_response(path: Path | None) -> FileResponse:
    if path is None:
        raise HTTPException(status_code=404, detail="Aset Swagger tidak ditemukan")
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Jalankan npm ci --prefix swagger_portal untuk memasang aset Swagger")
    return FileResponse(path, media_type="text/javascript" if path.suffix == ".js" else "text/css")


@router.get("/docs/assets/{asset}", name="docs_asset")
def documentation_asset(asset: str, principal: DocsPrincipal) -> FileResponse:
    return _asset_response(VIEWER_ASSETS.get(asset))


@router.get("/docs/editor/assets/{asset:path}", name="docs_editor_asset")
def documentation_editor_asset(asset: str, principal: DocsPrincipal) -> FileResponse:
    _require_editor_access(principal)
    if asset in EDITOR_ASSETS:
        return _asset_response(EDITOR_ASSETS[asset])
    # The standalone bundle locates workers relative to its script URL.
    candidate = (EDITOR_BUNDLE / asset).resolve()
    if (
        candidate.is_relative_to(EDITOR_BUNDLE.resolve())
        and candidate.suffix == ".js"
        and candidate.is_file()
    ):
        return _asset_response(candidate)
    raise HTTPException(status_code=404, detail="Aset Swagger Editor tidak ditemukan")
