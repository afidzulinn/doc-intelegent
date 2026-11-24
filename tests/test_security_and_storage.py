"""TDD tests for offline network guard, encrypted storage, PII log redaction, and file validation."""

from __future__ import annotations

import io
import logging
import socket
from pathlib import Path

import fitz
import pytest
from PIL import Image

from app.security import (
    EncryptedFileStore,
    RedactingLogFilter,
    ValidationError,
    enable_offline_network_guard,
    mask_nik,
    validate_upload_payload,
)


def test_nik_masking_preserves_string_and_masks_default() -> None:
    nik = "0012345678900001"  # leading zeros preserved as string
    assert mask_nik(nik) == "************0001"
    assert mask_nik(nik, allow_unmasked=True) == "0012345678900001"


def test_encrypted_file_store_encrypts_at_rest_and_wipes(tmp_path: Path) -> None:
    store = EncryptedFileStore(root_dir=tmp_path / "private")
    plaintext = b"%PDF-1.7 SECRET KTP CONTENT 3171011508900001"
    key = store.save_bytes("doc-1/v1/original.bin", plaintext)

    disk_path = tmp_path / "private" / key
    assert disk_path.exists()
    raw_on_disk = disk_path.read_bytes()
    assert b"3171011508900001" not in raw_on_disk
    assert b"%PDF" not in raw_on_disk
    assert store.read_bytes(key) == plaintext

    store.delete_key(key)
    assert not disk_path.exists()


def test_encrypted_file_store_blocks_path_traversal(tmp_path: Path) -> None:
    store = EncryptedFileStore(root_dir=tmp_path / "private")
    with pytest.raises(ValueError):
        store.save_bytes("../../escape.bin", b"bad")


def test_pii_log_redaction_strips_nik_ocr_prompt_and_images() -> None:
    stream = io.StringIO()
    logger = logging.getLogger("test_docintel_redaction")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingLogFilter())
    logger.addHandler(handler)

    logger.info(
        "Processed KTP for NIK 3171011508900001",
        extra={
            "ocr_text": "PROVINSI DKI JAKARTA 3171011508900001",
            "prompt": "Answer question using secret context",
            "image_bytes": b"\x89PNG...",
            "document_id": "doc-123",
        },
    )
    output = stream.getvalue()
    assert "3171011508900001" not in output
    assert "[REDACTED_NIK]" in output


def test_offline_network_guard_blocks_external_and_allows_loopback() -> None:
    with enable_offline_network_guard():
        with pytest.raises(PermissionError, match="OFFLINE_MODE"):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.connect(("8.8.8.8", 53))
            finally:
                sock.close()

        # Loopback socket bind + connect must remain allowed for local Postgres and llama.cpp
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            cli.connect(("127.0.0.1", port))
        finally:
            cli.close()
            srv.close()


def test_upload_validation_checks_magic_bytes_size_pages_and_dimensions() -> None:
    # Spoofed extension: claims .pdf, actually executable/garbage bytes
    with pytest.raises(ValidationError, match="magic|tipe file"):
        validate_upload_payload("fake.pdf", b"MZ\x90\x00not_a_pdf", max_bytes=10_000_000, max_pages=10, max_dim=4000)

    # Oversized image dimensions
    img = Image.new("RGB", (4500, 100), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    with pytest.raises(ValidationError, match="(?i)dimensi|dimension"):
        validate_upload_payload("huge.png", buf.getvalue(), max_bytes=10_000_000, max_pages=10, max_dim=4000)

    # Too many PDF pages
    pdf = fitz.open()
    for _ in range(4):
        pdf.new_page()
    pdf_bytes = pdf.tobytes()
    pdf.close()
    with pytest.raises(ValidationError, match="halaman|page"):
        validate_upload_payload("many.pdf", pdf_bytes, max_bytes=10_000_000, max_pages=3, max_dim=4000)

    # Valid PNG passes
    valid_img = Image.new("RGB", (600, 400), color=(240, 240, 240))
    vbuf = io.BytesIO()
    valid_img.save(vbuf, format="PNG")
    meta = validate_upload_payload("ktp.png", vbuf.getvalue(), max_bytes=10_000_000, max_pages=10, max_dim=4000)
    assert meta.mime_type == "image/png"
    assert meta.page_count == 1
