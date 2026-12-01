"""Application configuration loaded from environment or .env."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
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

    paddle_cache_dir: Path = REPO_ROOT / "models" / "paddleocr"
    # One of the keys in app.ocr_engines.ENGINES. Changing it needs a restart.
    ocr_engine: str = "ppocrv5_mobile"
    # "auto" uses ONNX Runtime when the engine has inference.onnx files, otherwise Paddle.
    ocr_backend: str = "auto"
    # "cpu" or "gpu". The card is reached through onnxruntime-gpu (see app.ocr_gpu for what it needs).
    ocr_device: str = "cpu"
    # The most graphics memory the OCR may take when it reads on the card, shared by its three models.
    ocr_gpu_memory_mb: int = 3072
    # TEMPORARY until the RAG modules are deleted (a benchmark still imports them)
    embedding_model_path: Path = REPO_ROOT / "models" / "multilingual-e5-small"
    llm_transport: Literal["langchain", "httpx", "ai_sdk"] = "langchain"
    llm_server_url: str = "http://127.0.0.1:8081"
    llm_model_name: str = "Qwen3-1.7B-Q4_K_M.gguf"
    llm_context_tokens: int = 3072
    llm_max_tokens: int = 256
    langfuse_enabled: bool = False
    langfuse_host: str = "http://127.0.0.1:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    # A dense scanned page read sideways needs up to about 40 s of CPU OCR on the reference laptop
    worker_page_timeout_seconds: int = 120
    worker_max_memory_mb: int = 2048
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pdf_pages: int = 50
    max_image_dimension: int = 8000


settings = Settings()
