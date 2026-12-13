"""Isolated extraction worker. The parent can kill this process on timeout."""

from __future__ import annotations

import json
import sys

from app.services.ocr import _extract_sync


def main() -> None:
    input_path, output_path, mime, language, max_pages = sys.argv[1:6]
    with open(input_path, "rb") as handle:
        data = handle.read()
    try:
        pages, engine = _extract_sync(data, mime, language, int(max_pages))
        payload = {
            "ok": True,
            "engine": engine,
            "pages": [page.model_dump() for page in pages],
        }
    except Exception as exc:  # noqa: BLE001 - serialized to the parent
        payload = {
            "ok": False,
            "code": getattr(exc, "code", "extraction_failed"),
            "message": getattr(exc, "message", "The file could not be read."),
            "status": getattr(exc, "status_code", 400),
        }
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)


if __name__ == "__main__":
    main()
