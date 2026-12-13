"""Real document text extraction: PDF text, OCR, TXT and DOCX.

Extraction runs in a separate Python process. A timeout kills that process, so
a malformed file cannot keep a worker thread alive indefinitely.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile

from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.core.image_validation import inspect_image
from app.schemas.documents import OcrResult, PageText

OCR_LANG_PATTERN = re.compile(r"^[a-z]{3}(\+[a-z]{3}){0,4}$")


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_bytes(data: bytes, language: str) -> str:
    import pytesseract
    from PIL import Image

    inspect_image(data)
    try:
        with Image.open(io.BytesIO(data)) as image:
            rgb = image.convert("RGB")
            if max(rgb.size) > 4000:
                rgb.thumbnail((4000, 4000))
            return pytesseract.image_to_string(rgb, lang=language)
    except pytesseract.TesseractNotFoundError as exc:
        raise ProviderError(
            "ocr_unavailable",
            "The OCR engine is not installed on the server. Install Tesseract 5.",
            503,
        ) from exc
    except Exception as exc:  # noqa: BLE001 - provider surfaces a clean message
        raise AppError("ocr_failed", "OCR could not read this image.") from exc


def _extract_pdf(data: bytes, language: str, max_pages: int) -> tuple[list[PageText], bool]:
    try:
        import pymupdf
    except ImportError as exc:
        raise ProviderError("pdf_unavailable", "PDF support is not installed on the server.", 503) from exc

    pages: list[PageText] = []
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        if document.needs_pass:
            raise AppError("encrypted_pdf", "This PDF is password protected and cannot be read.")
        page_total = document.page_count
        if page_total == 0:
            raise AppError("empty_document", "The PDF has no pages.")
        if page_total > max_pages:
            raise AppError("too_many_pages", f"The PDF has more than {max_pages} pages.", 413)
        for index, page in enumerate(document):
            text = page.get_text("text").strip()
            method = "text"
            if len(text) < 20:
                if not tesseract_available():
                    text = text or ""
                    method = "none"
                else:
                    from PIL import Image

                    pixmap = page.get_pixmap(dpi=200)
                    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    ocr_text = _ocr_bytes(buffer.getvalue(), language).strip()
                    if len(ocr_text) > len(text):
                        text, method = ocr_text, "ocr"
            pages.append(PageText(page=index + 1, text=text, method=method))
    finally:
        document.close()
    return pages, False


def _check_docx_archive(data: bytes) -> None:
    settings = get_settings()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > settings.max_docx_entries:
                raise AppError("docx_too_complex", "The DOCX archive has too many entries.", 413)
            total = 0
            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/"):
                    raise AppError("invalid_docx", "The DOCX archive contains an unsafe path.")
                total += info.file_size
                if info.file_size > settings.max_upload_mb * 1024 * 1024:
                    raise AppError("docx_too_large", "A DOCX entry is too large.", 413)
                if info.compress_size and info.file_size / max(1, info.compress_size) > settings.max_docx_ratio:
                    raise AppError("docx_too_large", "The DOCX compression ratio is unsafe.", 413)
            if total > settings.max_docx_uncompressed_mb * 1024 * 1024:
                raise AppError("docx_too_large", "The DOCX expands beyond the allowed size.", 413)
    except zipfile.BadZipFile as exc:
        raise AppError("invalid_docx", "The DOCX file is damaged.") from exc


def _extract_docx(data: bytes) -> str:
    try:
        import docx
    except ImportError as exc:
        raise ProviderError("docx_unavailable", "DOCX support is not installed.", 503) from exc
    _check_docx_archive(data)
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise AppError("invalid_docx", "The DOCX file could not be read.") from exc
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _extract_sync(data: bytes, mime: str, language: str, max_pages: int):
    if mime == "application/pdf":
        pages, _ = _extract_pdf(data, language, max_pages)
        engine = "pymupdf+tesseract" if any(p.method == "ocr" for p in pages) else "pymupdf"
        return pages, engine
    if mime in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        if not tesseract_available():
            raise ProviderError(
                "ocr_unavailable",
                "The OCR engine is not installed on the server. Install Tesseract 5.",
                503,
            )
        text = _ocr_bytes(data, language).strip()
        return [PageText(page=1, text=text, method="ocr")], "tesseract"
    if mime == "text/plain":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", "replace")
        return [PageText(page=1, text=text.strip(), method="text")], "native"
    if mime.endswith("wordprocessingml.document"):
        return [PageText(page=1, text=_extract_docx(data), method="text")], "python-docx"
    raise AppError("unsupported_file", "This file type cannot be read.")


def _truncate_pages(pages: list[PageText], max_chars: int) -> tuple[list[PageText], bool]:
    kept: list[PageText] = []
    used = 0
    for page in pages:
        remaining = max_chars - used
        if remaining <= 0:
            break
        text = page.text[:remaining]
        if text:
            kept.append(page.model_copy(update={"text": text}))
            used += len(text)
        if len(text) < len(page.text):
            break
    return kept, used < sum(len(page.text) for page in pages)


async def _run_worker(data: bytes, mime: str, language: str, max_pages: int, timeout: float):
    input_path = output_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as source:
            source.write(data)
            input_path = source.name
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as target:
            output_path = target.name
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "app.services.ocr_worker",
            input_path,
            output_path,
            mime,
            language,
            str(max_pages),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(process.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            raise AppError("ocr_timeout", "Reading this file took too long. Try a smaller file.", 504)
        if process.returncode != 0:
            raise AppError("extraction_failed", "The file could not be processed.")
        with open(output_path, encoding="utf-8") as handle:
            payload = json.load(handle)
        if not payload.get("ok"):
            raise AppError(
                payload.get("code", "extraction_failed"),
                payload.get("message", "The file could not be read."),
                int(payload.get("status", 400)),
            )
        pages = [PageText(**page) for page in payload["pages"]]
        return pages, str(payload.get("engine", "unknown"))
    finally:
        for path in (input_path, output_path):
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass


async def extract_document(
    data: bytes, mime: str, filename: str, language: str = "eng"
) -> OcrResult:
    if not OCR_LANG_PATTERN.match(language):
        raise AppError("invalid_language", "The OCR language code is not valid.")
    settings = get_settings()
    pages, engine = await _run_worker(
        data, mime, language, settings.max_pdf_pages, settings.ocr_timeout_seconds
    )
    pages, truncated = _truncate_pages(pages, settings.max_document_chars)
    combined = "\n\n".join(
        f"[Page {p.page}]\n{p.text}" if len(pages) > 1 else p.text for p in pages
    ).strip()
    if not combined:
        raise AppError(
            "no_extractable_text",
            "No text could be read from this document. It may be blank or too low resolution.",
        )
    return OcrResult(
        text=combined,
        pages=pages,
        engine=engine,
        filename=filename,
        mime=mime,
        char_count=len(combined),
        truncated=truncated,
    )
