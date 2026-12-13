"""Decode and validate untrusted image bytes before OCR or storage."""

from __future__ import annotations

import io

from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import sniff_image

GENERATED_TYPES = {"image/jpeg", "image/png", "image/webp"}


def inspect_image(data: bytes, *, generated: bool = False, max_mb: int | None = None) -> tuple[str, int, int]:
    settings = get_settings()
    limit = (max_mb or settings.max_generated_image_mb) * 1024 * 1024
    if not data:
        raise AppError("empty_image", "The image is empty.")
    if len(data) > limit:
        raise AppError("image_too_large", "The image is larger than the allowed size.", 413)
    mime = sniff_image(data)
    if generated and mime not in GENERATED_TYPES:
        raise AppError("invalid_image_type", "The image provider returned an unsupported image.", 502)
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if width <= 0 or height <= 0:
                raise AppError("invalid_image", "The image has no usable size.")
            if width * height > settings.max_image_pixels:
                raise AppError(
                    "image_too_large",
                    f"The image is larger than {settings.max_image_pixels:,} pixels.",
                    413,
                )
            if max(width, height) > 12_000:
                raise AppError("image_too_large", "The image dimensions are too large.", 413)
            image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise AppError("invalid_image", "The image data is damaged or not a supported image.") from exc
    return mime, width, height
