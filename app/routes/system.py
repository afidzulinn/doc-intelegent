"""Choosing the database, the OCR engine, and the reading device from the sign-in page.

These two routes work before sign-in, because the database holds the accounts. They are limited to
requests from this computer, and they only exist in a server started by `scripts.run_demo`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app import api_reference
from app.launcher import LaunchConfig, Launcher, describe_options, docker_database_reachable, validation_error

router = APIRouter()

LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}


class SystemConfigRequest(BaseModel):
    database: Literal["builtin", "docker"]
    ocr_engine: str | None = Field(default=None, pattern=r"^[a-z0-9_]+$", description="Kosongkan untuk tetap memakai pembaca tulisan yang sekarang.")
    ocr_device: Literal["cpu", "gpu"] | None = Field(default=None, description="Kosongkan untuk tetap memakai perangkat baca yang sekarang.")


def _launcher(request: Request) -> Launcher | None:
    return getattr(request.app.state, "launcher", None)


def _require_local(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in LOOPBACK_CLIENTS:
        raise HTTPException(status_code=403, detail="Pengaturan sistem hanya bisa diubah dari komputer ini.")


@router.get("/system/config", **api_reference.SYSTEM_CONFIG)
def get_system_config(request: Request) -> dict[str, Any]:
    _require_local(request)
    launcher = _launcher(request)
    if launcher is None:
        return {"managed": False}
    return {"managed": True, **describe_options(launcher.config)}


@router.post("/system/config", **api_reference.SYSTEM_CONFIG_APPLY)
def apply_system_config(request: Request, req: SystemConfigRequest) -> dict[str, Any]:
    _require_local(request)
    launcher = _launcher(request)
    if launcher is None:
        raise HTTPException(status_code=409, detail="Server ini tidak dijalankan lewat scripts.run_demo, jadi pengaturannya tidak bisa diubah dari web.")
    config = LaunchConfig(
        database=req.database,
        ocr_engine=req.ocr_engine or launcher.config.ocr_engine,
        ocr_device=req.ocr_device or launcher.config.ocr_device,
    )
    problem = validation_error(config)
    if problem is None and config.database == "docker" and not docker_database_reachable():
        problem = "PostgreSQL di Docker belum menyala. Jalankan: docker compose up -d postgres"
    if problem is not None:
        raise HTTPException(status_code=422, detail=problem)
    launcher.request_restart(config)
    return {"status": "restarting", "current": asdict(config)}
