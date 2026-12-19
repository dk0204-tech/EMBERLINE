"""Dataset loading, preparation, split files and manifests for training."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from forge_kit import ROOT
from app.services.forge_datasets import build_quality_report, normalize_license


def slug(value: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-").lower()
    return clean[:60] or "dataset"


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"line_{line_number}:invalid_json") from exc
            if not isinstance(parsed, dict):
                raise ValueError(f"line_{line_number}:not_an_object")
            entries.append(parsed)
    return entries


def write_jsonl(path: Path, entries: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(
        json.dumps({"messages": entry.get("messages", [])}, ensure_ascii=False) for entry in entries
    )
    path.write_text(lines + ("\n" if lines else ""), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_dataset(
    *,
    jsonl_path: str | Path,
    name: str,
    source: str,
    license_value: str,
    license_url: str | None,
    license_confirmed: bool,
    redact_pii: bool = False,
    version: int = 1,
) -> dict[str, Any]:
    entries = load_jsonl(jsonl_path)
    report = build_quality_report(
        entries,
        license_value=license_value,
        license_url=license_url,
        license_confirmed=license_confirmed,
        source=source,
        redact=redact_pii,
    )
    if not report["valid"]:
        raise ValueError("dataset_invalid:" + ",".join(report["errors"][:10]))
    normalized = report["entries"]
    split_indices = report["split_indices"]
    folder = ROOT / "datasets" / "processed" / f"{slug(name)}-v{version}"
    folder.mkdir(parents=True, exist_ok=True)
    file_hashes: dict[str, str] = {}
    for split in ("train", "validation", "test"):
        selected = [normalized[index] for index in split_indices.get(split, [])]
        file_hashes[split] = write_jsonl(folder / f"{split}.jsonl", selected)
    manifest = {
        "name": name,
        "version": version,
        "source": source.strip(),
        "license": normalize_license(license_value),
        "license_url": license_url,
        "content_hash": report["content_hash"],
        "row_count": report["row_count"],
        "splits": report["splits"],
        "split_files": {split: f"{split}.jsonl" for split in ("train", "validation", "test")},
        "split_file_hashes": file_hashes,
        "prepared_from": {
            "filename": Path(jsonl_path).name,
            "sha256": hashlib.sha256(Path(jsonl_path).read_bytes()).hexdigest(),
        },
        "quality_report": {
            key: value
            for key, value in report.items()
            if key not in {"entries", "normalized_entries", "split_indices"}
        },
        "created_by": "emberline-forge-training",
    }
    manifest_dir = ROOT / "datasets" / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{slug(name)}-v{version}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    manifest["output_dir"] = str(folder)
    return manifest
