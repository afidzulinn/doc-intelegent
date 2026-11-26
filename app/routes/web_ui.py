"""Serve the locally bundled React + TypeScript application from app/web_static/."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from app.config import REPO_ROOT

router = APIRouter()
STATIC_DIR = REPO_ROOT / "app" / "web_static"


def _serve_index() -> FileResponse | HTMLResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        return HTMLResponse(
            """<!doctype html><html lang="id"><head><meta charset="utf-8"><title>DocIntel Lokal</title></head>
            <body><main><h1>Bundle frontend belum dibangun</h1>
            <p>Jalankan <code>npm --prefix web run build</code> atau <code>python -m scripts.run_demo</code>.</p>
            </main></body></html>""",
            status_code=503,
        )
    return FileResponse(index_file, media_type="text/html; charset=utf-8")


@router.get("/", include_in_schema=False, response_model=None)
def web_root() -> FileResponse | HTMLResponse:
    return _serve_index()


@router.get("/dokumen", include_in_schema=False, response_model=None)
@router.get("/chat", include_in_schema=False, response_model=None)
@router.get("/evaluasi", include_in_schema=False, response_model=None)
@router.get("/sizing", include_in_schema=False, response_model=None)
def web_spa_routes() -> FileResponse | HTMLResponse:
    return _serve_index()


@router.get("/assets/{asset_path:path}", include_in_schema=False)
def web_static_asset(asset_path: str) -> FileResponse:
    base = STATIC_DIR.resolve()
    candidate = (STATIC_DIR / "assets" / asset_path).resolve()
    if base not in candidate.parents or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Aset statis tidak ditemukan")
    media = None
    if candidate.suffix == ".js":
        media = "application/javascript; charset=utf-8"
    elif candidate.suffix == ".css":
        media = "text/css; charset=utf-8"
    elif candidate.suffix == ".svg":
        media = "image/svg+xml"
    return FileResponse(candidate, media_type=media)
