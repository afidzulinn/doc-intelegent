"""Application configuration loaded from environment or .env."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(REPO_ROOT / ".env"), extra="ignore")

    database_owner_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/docintel"
    database_app_url: str = "postgresql+psycopg://docintel_app:docintel_local_secret@127.0.0.1:5432/docintel"
    database_app_password: str = "docintel_local_secret"
    use_embedded_postgres: bool = True
    embedded_postgres_dir: Path = REPO_ROOT / ".pgdata"

    jwt_secret_key: str = "docintel-dev-jwt-secret-change-in-prod-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    # Base64 urlsafe 32-byte key (44 chars with padding) for Fernet AES-128-CBC + HMAC-SHA256
    storage_fernet_key: str = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
    private_storage_dir: Path = REPO_ROOT / "storage" / "private"
    backup_storage_dir: Path = REPO_ROOT / "storage" / "backups"
    backup_retention_days: int = 30

    offline_mode: bool = True
    workflow_enabled: bool = False
    require_human_review: bool = False
    qwen_vl_enabled: bool = False
    qwen_vl_timeout_seconds: int = Field(90, ge=1, le=300)
    qwen_vl_max_pages: int = Field(3, ge=1, le=12)
    # Share of text lines that must reach a field before the model reads the rest. Calibrate on labelled pages.
    reading_coverage_target: float = Field(0.85, ge=0, le=1)

    @property
    def review_locked(self) -> bool:
        return self.require_human_review or self.qwen_vl_enabled

    agentic_ocr_enabled: bool = False
    agentic_ocr_mode: Literal["off", "shadow", "assisted", "active"] = "shadow"
    agent_max_refinement_rounds: int = Field(3, ge=0, le=12)
    agent_max_actions_per_page: int = Field(12, ge=0, le=32)
    agent_max_actions_per_document: int = Field(24, ge=0, le=128)
    agent_max_region_retries_per_field: int = Field(2, ge=0, le=6)
    agent_max_no_improvement_rounds: int = Field(2, ge=1, le=12)
    agent_max_alternative_ocr_runs: int = Field(1, ge=0, le=3)
    agent_page_timeout_seconds: float = Field(60, gt=0, le=600)
    agent_document_timeout_seconds: float = Field(180, gt=0, le=3600)
    agent_local_vlm_enabled: bool = False
    agent_local_vlm_port: int | None = Field(None, ge=1024, le=65535)
    agent_learned_policy_enabled: bool = False
    agent_compute_weight: float = Field(0.25, ge=0, le=1)
    agent_risk_weight: float = Field(0.5, ge=0, le=1)

    @field_validator("agentic_ocr_mode", mode="before")
    @classmethod
    def normalize_agent_mode(cls, value: str) -> str:
        return value.strip().lower()

    @property
    def agent_mode(self) -> str:
        return self.agentic_ocr_mode if self.agentic_ocr_enabled else "off"

    paddle_cache_dir: Path = REPO_ROOT / "models" / "paddleocr"
    # Runs written by scripts/evaluate_document_intelligence.py; the Benchmark page reads the newest.
    evaluation_reports_dir: Path = REPO_ROOT / "reports" / "evaluation"
    # One of the keys in app.ocr_engines.ENGINES. Changing it needs a restart.
    ocr_engine: str = "ppocrv5_mobile"
    # "auto" uses ONNX Runtime when the engine has inference.onnx files, otherwise Paddle.
    ocr_backend: str = "auto"
    # "cpu" or "gpu". Defaults to "gpu" (via onnxruntime-gpu CUDAExecutionProvider; see app.ocr_gpu).
    ocr_device: str = "gpu"
    # "auto" uses gated FP16 ONNX models on GPU when available, "fp16" forces FP16, "fp32" forces FP32.
    ocr_precision: str = "auto"
    # "auto" re-recognizes low-confidence GPU crops (<0.88) with PP-OCRv6_medium_rec when installed; "off" disables.
    ocr_cascade_rec: str = "auto"
    # The most graphics memory the OCR may take when it reads on the card, shared by its three models.
    ocr_gpu_memory_mb: int = 3072

    # A dense scanned page read sideways needs up to about 40 s of CPU OCR on the reference laptop
    worker_page_timeout_seconds: int = 120
    worker_max_memory_mb: int = 2048
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pdf_pages: int = 50
    max_image_dimension: int = 8000


settings = Settings()
