from __future__ import annotations

import io

import pytest
from httpx import AsyncClient

from app.services.ocr import extract_document, tesseract_available


def make_pdf(text: str) -> bytes:
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 100), text, fontsize=14)
    data = document.tobytes()
    document.close()
    return data


async def test_pdf_text_extraction(client: AsyncClient) -> None:
    pdf = make_pdf("Emberline document intelligence test")
    response = await client.post(
        "/api/v1/ocr", files={"file": ("sample.pdf", pdf, "application/pdf")}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Emberline document intelligence test" in body["text"]
    assert body["pages"][0]["page"] == 1
    assert body["engine"].startswith("pymupdf")


async def test_plain_text_extraction(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/ocr", files={"file": ("notes.txt", b"hello from a text file", "text/plain")}
    )
    assert response.status_code == 200
    assert response.json()["text"] == "hello from a text file"


async def test_unsupported_file_rejected_by_signature(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/ocr",
        files={"file": ("fake.png", b"MZ\x90\x00binary-executable", "image/png")},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unsupported_file"


async def test_oversized_upload_rejected(client: AsyncClient, settings) -> None:
    settings.max_upload_mb = 1
    response = await client.post(
        "/api/v1/ocr", files={"file": ("big.txt", b"a" * (1024 * 1024 + 5), "text/plain")}
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


async def test_empty_document_has_clear_error(client: AsyncClient) -> None:
    pdf = make_pdf("   ")
    response = await client.post(
        "/api/v1/ocr", files={"file": ("blank.pdf", pdf, "application/pdf")}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "no_extractable_text"


async def test_invalid_ocr_language(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/ocr",
        data={"language": "../eng"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_language"


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract binary is not installed")
async def test_image_ocr(client: AsyncClient) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (600, 160), "white")
    ImageDraw.Draw(image).text((20, 60), "EMBERLINE OCR 2026", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    response = await client.post(
        "/api/v1/ocr", files={"file": ("scan.png", buffer.getvalue(), "image/png")}
    )
    assert response.status_code == 200
    assert "EMBERLINE" in response.json()["text"].upper()


async def test_docx_extraction(client: AsyncClient) -> None:
    import docx

    document = docx.Document()
    document.add_heading("Report", level=1)
    document.add_paragraph("Quarterly figures are stable.")
    buffer = io.BytesIO()
    document.save(buffer)
    response = await client.post(
        "/api/v1/ocr",
        files={
            "file": (
                "report.docx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 200
    assert "Quarterly figures are stable." in response.json()["text"]


async def test_pdf_page_limit(client: AsyncClient, settings) -> None:
    import fitz

    settings.max_pdf_pages = 1
    document = fitz.open()
    document.new_page()
    document.new_page()
    data = document.tobytes()
    document.close()
    response = await client.post("/api/v1/ocr", files={"file": ("two.pdf", data, "application/pdf")})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_many_pages"
