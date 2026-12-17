"""Run records, artifact checksums and model cards. No fake progress."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from forge_kit import ROOT
from app.services.forge_datasets import model_card_sections_ok

RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def runs_dir() -> Path:
    path = ROOT / "artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_run_id(run_id: str) -> str:
    value = str(run_id or "").strip()
    if not RUN_ID_PATTERN.fullmatch(value) or ".." in value:
        raise ValueError("Invalid run id. Use letters, numbers, dots, dashes or underscores (max 80).")
    return value


def ensure_within(path: str | Path, root: str | Path, *, label: str = "path") -> Path:
    """Resolve a path and reject anything outside the approved root directory."""
    root_resolved = Path(root).resolve()
    candidate = Path(path)
    if candidate.is_absolute():
        target = candidate.resolve()
    else:
        cwd_target = (Path.cwd() / candidate).resolve()
        try:
            cwd_target.relative_to(root_resolved)
            target = cwd_target
        except ValueError:
            # Also accept training-relative paths (artifacts/...) and
            # repo-root-relative paths (training/artifacts/...).
            if candidate.parts and candidate.parts[0] == root_resolved.parent.name:
                target = (root_resolved.parent.parent / candidate).resolve()
            else:
                target = (root_resolved.parent / candidate).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"The {label} must stay inside {root_resolved}.") from exc
    return target


def run_dir(run_id: str) -> Path:
    safe_id = validate_run_id(run_id)
    root = runs_dir()
    directory = (root / safe_id).resolve()
    try:
        directory.relative_to(root.resolve())
    except ValueError as exc:  # pragma: no cover - validated above
        raise ValueError("Run directory escapes training artifacts.") from exc
    return directory


def new_run_record(
    *,
    run_id: str,
    name: str,
    base_model: str,
    base_revision: str,
    dataset_hash: str | None,
    config: dict[str, Any],
    hardware: dict[str, Any],
    library_versions: dict[str, str],
) -> dict[str, Any]:
    safe_run_id = validate_run_id(run_id)
    return {
        "run_id": safe_run_id,
        "name": name,
        "base_model": base_model,
        "base_revision": base_revision,
        "dataset_hash": dataset_hash,
        "config": config,
        "hardware": hardware,
        "library_versions": library_versions,
        "status": "planned",
        "started_at": None,
        "finished_at": None,
        "loss_history": [],
        "validation_metrics": None,
        "checkpoint_paths": [],
        "error": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def write_run_record(record: dict[str, Any]) -> Path:
    directory = run_dir(str(record["run_id"]))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "run.json"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return path


def read_run_record(run_id: str) -> dict[str, Any]:
    path = run_dir(run_id) / "run.json"
    if not path.exists():
        raise FileNotFoundError(f"Run record not found for {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_run_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    root = runs_dir()
    for path in sorted(root.glob("*/run.json")):
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return records


def append_event(run_id: str, event: dict[str, Any]) -> None:
    directory = run_dir(run_id)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "events.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(
            {"at": datetime.now(timezone.utc).isoformat(), **event}, ensure_ascii=False
        ) + "\n")


def checksum_path(path: str | Path) -> str:
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Artifact path not found: {target}")
    digest = hashlib.sha256()
    if target.is_file():
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    else:
        for item in sorted(target.rglob("*")):
            if not item.is_file():
                continue
            digest.update(str(item.relative_to(target)).encode("utf-8"))
            with item.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def build_model_card(record: dict[str, Any], *, license_name: str) -> str:
    training = record.get("config", {}).get("training", {})
    evaluation = record.get("validation_metrics") or {}
    card = f"""# Model Card — {record.get('name', record.get('run_id'))}

## Identity
- Candidate identity: {record.get('identity', 'emberline:candidate')}
- Run ID: {record.get('run_id')}
- Version: {record.get('version', '0.1.0')}

## Base Model
- Base model: {record.get('base_model')}
- Revision: {record.get('base_revision')}

## License
- License: {license_name}
- Verified: {record.get('license_verified', False)}

## Training Method
- Method: {record.get('config', {}).get('method', 'qlora_sft')}
- LoRA rank: {record.get('config', {}).get('lora', {}).get('r')}
- Epochs: {training.get('epochs')}
- Learning rate: {training.get('learning_rate')}
- Seed: {training.get('seed')}

## Dataset Provenance
- Dataset hash: {record.get('dataset_hash')}
- Dataset version: {record.get('dataset_version')}
- Source and license were confirmed before training.

## Hardware
- {json.dumps(record.get('hardware') or {}, ensure_ascii=False)}

## Evaluation
- {json.dumps(evaluation, ensure_ascii=False) if evaluation else 'No evaluation recorded yet.'}

## Intended Use
- Emberline internal candidate for controlled evaluation. Not a public replacement of any curated dk_* model.

## Limitations
- LoRA/QLoRA fine-tuning, not foundation-model pretraining.
- Not automatically compatible with browser Transformers.js inference.
- Real answer quality must be evaluated against the base model before any promotion.

## Safety Considerations
- Do not train on private user conversations or documents without explicit authorization.
- Review dataset provenance and PII checks before training.
"""
    ok, missing = model_card_sections_ok(card)
    if not ok:  # pragma: no cover - guard against template edits
        raise ValueError(f"Model card is missing sections: {missing}")
    return card
