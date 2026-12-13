"""Upload and model-id validation helpers."""

from __future__ import annotations

import io
import zipfile

from app.core.errors import AppError

IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def detect_mime(data: bytes) -> str | None:
    """Detect a file type from its magic bytes, never from its name."""
    for signature, mime in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = archive.namelist()
            if "word/document.xml" in names:
                return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            return "application/zip"
        except zipfile.BadZipFile:
            return None
    if b"\x00" not in data[:4096]:
        try:
            data[:4096].decode("utf-8")
            return "text/plain"
        except UnicodeDecodeError:
            return None
    return None


def validate_upload(data: bytes, filename: str, max_mb: int) -> str:
    if not data:
        raise AppError("empty_file", "The uploaded file is empty.")
    if len(data) > max_mb * 1024 * 1024:
        raise AppError("file_too_large", f"The file is larger than {max_mb} MB.", 413)
    mime = detect_mime(data)
    if mime is None:
        raise AppError("unsupported_file", f"The file type of '{filename}' is not supported.")
    return mime


def sniff_image(data: bytes) -> str:
    mime = detect_mime(data)
    if mime not in IMAGE_MIME_TYPES:
        raise AppError("unsupported_image", "Please upload a PNG, JPEG, WEBP or GIF image.")
    return mime


def allowed_values(config: object, field: str) -> list[str]:
    """Read valid values from a literal-style configuration attribute when present."""
    return list(getattr(config, field, []))
