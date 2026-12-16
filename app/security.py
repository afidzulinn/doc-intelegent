"""Security controls: offline egress guard, Fernet encryption at rest, PII log redaction, upload magic-byte validation, and JWT/RBAC."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import ipaddress
import logging
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import bcrypt
import fitz
from cryptography.fernet import Fernet
from jose import JWTError, jwt
from PIL import Image

from app.config import settings

NIK_PATTERN = re.compile(r"\b\d{16}\b")
NPWP_PATTERN = re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b")
FORBIDDEN_LOG_EXTRA_KEYS = frozenset(
    {"ocr_text", "raw_ocr", "prompt", "image_bytes", "raw_bytes", "nik", "full_nik", "npwp"}
)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "0.0.0.0"})
_OFFLINE_GUARD_LOCK = threading.Lock()
_offline_guard_users = 0
_original_socket_methods = None


class ValidationError(ValueError):
    """Raised when an uploaded file fails content/size/page/dimension checks."""


@dataclass(frozen=True)
class ValidatedUploadMeta:
    filename: str
    mime_type: str
    file_size_bytes: int
    page_count: int
    sha256_hash: str


@dataclass(frozen=True)
class Principal:
    user_id: str
    tenant_id: str
    role: str
    permissions: frozenset[str] = field(default_factory=frozenset)

    def has_permission(self, perm: str) -> bool:
        return perm in self.permissions

    @property
    def allow_sensitive_pii(self) -> bool:
        return "pii:read_sensitive" in self.permissions

    @property
    def allow_unmasked_nik(self) -> bool:
        return "pii:read_unmasked" in self.permissions

    @property
    def allow_confidential(self) -> bool:
        return "confidential:read" in self.permissions


def mask_nik(value: str | None, allow_unmasked: bool = False) -> str | None:
    """Preserve NIK as string and mask all digits except last 4 by default."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return s
    if allow_unmasked:
        return s
    if len(s) <= 4:
        return "*" * len(s)
    return ("*" * (len(s) - 4)) + s[-4:]


def mask_sensitive_field(
    field_name: str,
    value: str | None,
    *,
    is_sensitive: bool = False,
    allow_unmasked: bool = False,
) -> str | None:
    """Mask personal/tax identifiers (NIK, NPWP) unless the caller holds pii:read_unmasked."""
    if value is None or allow_unmasked:
        return value
    s = str(value).strip()
    if not s:
        return s
    if field_name in {"nik", "npwp", "nomor_npwp"}:
        return mask_nik(s, allow_unmasked=False)
    if NIK_PATTERN.search(s) or NPWP_PATTERN.search(s):
        scrubbed = NIK_PATTERN.sub(lambda m: mask_nik(m.group(0)) or "", s)
        return NPWP_PATTERN.sub(lambda m: mask_nik(m.group(0)) or "", scrubbed)
    if is_sensitive and sum(ch.isdigit() for ch in s) >= 10:
        return mask_nik(s, allow_unmasked=False)
    return value


def _derive_fernet(raw_key: str) -> Fernet:
    raw_bytes = raw_key.encode("utf-8")
    try:
        decoded = base64.urlsafe_b64decode(raw_bytes)
        if len(decoded) == 32:
            return Fernet(base64.urlsafe_b64encode(decoded))
    except Exception:
        pass
    digest = hashlib.sha256(raw_bytes).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


class EncryptedFileStore:
    """Authenticated AES-128-CBC + HMAC-SHA256 (Fernet) private storage."""

    def __init__(self, root_dir: Path, fernet_key: str | None = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self._fernet = _derive_fernet(fernet_key or settings.storage_fernet_key)

    def seal(self, plaintext: bytes) -> bytes:
        """Protect a payload stored inline in the version transaction."""
        return self._fernet.encrypt(plaintext)

    def unseal(self, ciphertext: bytes) -> bytes:
        return self._fernet.decrypt(ciphertext)

    def _resolve_safe(self, rel_key: str) -> Path:
        cleaned = rel_key.replace("\\", "/").lstrip("/")
        parts = Path(cleaned).parts
        if not parts or any(p in ("..", ".") for p in parts):
            raise ValueError(f"Unsafe storage key rejected: {rel_key!r}")
        target = (self.root_dir / Path(*parts)).resolve()
        target.relative_to(self.root_dir)
        return target

    def save_bytes(self, rel_key: str, plaintext: bytes) -> str:
        cleaned = rel_key.replace("\\", "/").lstrip("/")
        target = self._resolve_safe(cleaned)
        target.parent.mkdir(parents=True, exist_ok=True)
        ciphertext = self.seal(plaintext)
        tmp_target = target.with_suffix(target.suffix + ".tmp")
        tmp_target.write_bytes(ciphertext)
        os.replace(tmp_target, target)
        return cleaned

    def read_bytes(self, rel_key: str) -> bytes:
        target = self._resolve_safe(rel_key)
        if not target.exists():
            raise FileNotFoundError(f"Encrypted object not found: {rel_key}")
        return self.unseal(target.read_bytes())

    def exists(self, rel_key: str) -> bool:
        try:
            return self._resolve_safe(rel_key).exists()
        except ValueError:
            return False

    def delete_key(self, rel_key: str) -> None:
        target = self._resolve_safe(rel_key)
        if target.exists() and target.is_file():
            size = target.stat().st_size
            if size > 0:
                with open(target, "r+b") as fh:
                    fh.write(b"\x00" * min(size, 1024 * 1024))
                    fh.flush()
            target.unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> int:
        target_dir = self._resolve_safe(prefix)
        removed = 0
        if target_dir.exists() and target_dir.is_dir():
            for child in sorted(target_dir.rglob("*"), reverse=True):
                if child.is_file():
                    self.delete_key(str(child.relative_to(self.root_dir)))
                    removed += 1
                elif child.is_dir():
                    try:
                        child.rmdir()
                    except OSError:
                        pass
            try:
                target_dir.rmdir()
            except OSError:
                pass
        return removed


class RedactingLogFilter(logging.Filter):
    """Scrubs 16-digit NIKs, OCR text, prompts, and raw images from application logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        scrubbed = NPWP_PATTERN.sub("[REDACTED_NPWP]", NIK_PATTERN.sub("[REDACTED_NIK]", msg))
        record.msg = scrubbed
        record.args = ()
        for bad_key in list(record.__dict__.keys()):
            if bad_key in FORBIDDEN_LOG_EXTRA_KEYS:
                record.__dict__[bad_key] = "[REDACTED]"
            elif isinstance(record.__dict__[bad_key], str):
                val = NIK_PATTERN.sub("[REDACTED_NIK]", record.__dict__[bad_key])
                record.__dict__[bad_key] = NPWP_PATTERN.sub("[REDACTED_NPWP]", val)
        return True


def get_safe_logger(name: str = "docintel") -> logging.Logger:
    logger = logging.getLogger(name)
    if not any(isinstance(f, RedactingLogFilter) for f in logger.filters):
        logger.addFilter(RedactingLogFilter())
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(RedactingLogFilter())
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def _is_loopback_address(address: Any) -> bool:
    if not isinstance(address, tuple) or len(address) < 2:
        return True  # Unix domain socket / named pipe
    host = str(address[0]).strip().lower()
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@contextlib.contextmanager
def enable_offline_network_guard() -> Iterator[None]:
    """Block Python socket connects to non-loopback addresses during processing."""
    global _offline_guard_users, _original_socket_methods
    with _OFFLINE_GUARD_LOCK:
        if not _offline_guard_users:
            original_connect = socket.socket.connect
            original_connect_ex = socket.socket.connect_ex
            _original_socket_methods = original_connect, original_connect_ex

            def guarded_connect(self: socket.socket, address: Any) -> Any:
                if not _is_loopback_address(address):
                    raise PermissionError(f"Outbound internet access blocked by OFFLINE_MODE policy: {address!r}")
                return original_connect(self, address)

            def guarded_connect_ex(self: socket.socket, address: Any) -> Any:
                if not _is_loopback_address(address):
                    raise PermissionError(f"Outbound internet access blocked by OFFLINE_MODE policy: {address!r}")
                return original_connect_ex(self, address)

            socket.socket.connect = guarded_connect  # type: ignore[assignment]
            socket.socket.connect_ex = guarded_connect_ex  # type: ignore[assignment]
        _offline_guard_users += 1
    try:
        yield
    finally:
        with _OFFLINE_GUARD_LOCK:
            _offline_guard_users -= 1
            if not _offline_guard_users:
                assert _original_socket_methods is not None
                socket.socket.connect, socket.socket.connect_ex = _original_socket_methods
                _original_socket_methods = None


def detect_mime_from_magic_bytes(raw_bytes: bytes) -> str:
    if raw_bytes.startswith(b"%PDF-"):
        return "application/pdf"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    if raw_bytes.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    raise ValidationError("Tipe file tidak valid berdasarkan magic bytes isi file (hanya PDF, PNG, JPEG, WEBP, TIFF, DOCX, XLSX)")


def validate_upload_payload(
    filename: str,
    raw_bytes: bytes,
    max_bytes: int | None = None,
    max_pages: int | None = None,
    max_dim: int | None = None,
) -> ValidatedUploadMeta:
    max_bytes = max_bytes or settings.max_upload_bytes
    max_pages = max_pages or settings.max_pdf_pages
    max_dim = max_dim or settings.max_image_dimension

    if not raw_bytes:
        raise ValidationError("File kosong tidak diizinkan")
    if len(raw_bytes) > max_bytes:
        raise ValidationError(f"Ukuran file melebihi batas maksimum ({len(raw_bytes)} > {max_bytes} byte)")

    mime_type = detect_mime_from_magic_bytes(raw_bytes)
    sha256_hash = hashlib.sha256(raw_bytes).hexdigest()

    if mime_type == "application/pdf":
        try:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
        except Exception as exc:
            raise ValidationError(f"PDF rusak atau tidak dapat diparsing: {exc}") from exc
        try:
            if doc.is_encrypted:
                raise ValidationError("PDF terenkripsi password tidak didukung")
            page_count = doc.page_count
            if page_count < 1 or page_count > max_pages:
                raise ValidationError(f"Jumlah halaman PDF ({page_count}) di luar batas 1..{max_pages}")
            for idx in range(page_count):
                rect = doc[idx].rect
                if rect.width > max_dim or rect.height > max_dim:
                    raise ValidationError(
                        f"Dimensi halaman PDF ke-{idx + 1} ({rect.width:.0f}x{rect.height:.0f}) melebihi batas {max_dim}"
                    )
        finally:
            doc.close()
    else:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                width, height = img.size
                img.verify()
        except Exception as exc:
            raise ValidationError(f"Gambar rusak atau tidak valid: {exc}") from exc
        if width > max_dim or height > max_dim or width < 16 or height < 16:
            raise ValidationError(f"Dimensi gambar ({width}x{height}) di luar batas aman (16..{max_dim} px)")
        page_count = 1

    return ValidatedUploadMeta(
        filename=Path(filename or "upload.bin").name,
        mime_type=mime_type,
        file_size_bytes=len(raw_bytes),
        page_count=page_count,
        sha256_hash=sha256_hash,
    )


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(
    subject: str,
    tenant_id: str,
    role: str,
    permissions: list[str],
    expires_seconds: int | None = None,
    *,
    audience: str | None = None,
) -> str:
    now = int(time.time())
    exp = now + (expires_seconds or settings.jwt_expire_minutes * 60)
    payload = {
        "sub": subject,
        "tenant_id": tenant_id,
        "role": role,
        "permissions": sorted(set(permissions)),
        "iat": now,
        "exp": exp,
    }
    if audience is not None:
        payload["aud"] = audience
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, *, audience: str | None = None) -> Principal:
    try:
        payload = jwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm], audience=audience,
            options={"require_aud": audience is not None},
        )
    except JWTError as exc:
        raise PermissionError("Token autentikasi tidak valid atau kedaluwarsa") from exc
    sub = payload.get("sub")
    tenant_id = payload.get("tenant_id")
    role = payload.get("role", "staff")
    perms = payload.get("permissions") or []
    if not sub or not tenant_id:
        raise PermissionError("Klaim token tidak lengkap")
    return Principal(
        user_id=str(sub),
        tenant_id=str(tenant_id),
        role=str(role),
        permissions=frozenset(str(p) for p in perms),
    )
