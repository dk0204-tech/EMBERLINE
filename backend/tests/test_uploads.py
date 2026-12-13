from app.core.errors import AppError
from app.core.security import detect_mime, sniff_image, validate_upload


def test_detects_png_jpeg_webp_pdf_text() -> None:
    assert detect_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert detect_mime(b"\xff\xd8\xffrest") == "image/jpeg"
    assert detect_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert detect_mime(b"%PDF-1.7") == "application/pdf"
    assert detect_mime(b"plain text") == "text/plain"


def test_extension_cannot_spoof_type() -> None:
    assert detect_mime(b"MZ\x90\x00") is None
    try:
        validate_upload(b"MZ\x90\x00", "photo.png", 10)
    except AppError as error:
        assert error.code == "unsupported_file"
    else:
        raise AssertionError("executable disguised as PNG was accepted")


def test_size_limit() -> None:
    try:
        validate_upload(b"x" * (2 * 1024 * 1024), "a.txt", 1)
    except AppError as error:
        assert error.code == "file_too_large"
        assert error.status_code == 413
    else:
        raise AssertionError("oversized upload was accepted")


def test_empty_file() -> None:
    try:
        validate_upload(b"", "empty.txt", 10)
    except AppError as error:
        assert error.code == "empty_file"
    else:
        raise AssertionError("empty file was accepted")


def test_sniff_image_rejects_pdf() -> None:
    try:
        sniff_image(b"%PDF-1.7")
    except AppError as error:
        assert error.code == "unsupported_image"
    else:
        raise AssertionError("PDF accepted as image")


async def test_vision_rejects_non_image(client) -> None:
    response = await client.post(
        "/api/v1/vision/analyze",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"prompt": "Describe"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unsupported_image"
