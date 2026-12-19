"""Training configuration loading and validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from forge_kit import ROOT


def base_models() -> list[dict[str, Any]]:
    path = ROOT / "configs" / "base_models.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("models") or [])


def find_base_model(model_id: str) -> dict[str, Any] | None:
    return next((item for item in base_models() if item["id"] == model_id), None)


def load_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if config.get("method") != "qlora_sft":
        errors.append("only_qlora_sft_is_supported")
    model = find_base_model(str(config.get("base_model") or ""))
    if model is None:
        errors.append("base_model_not_in_registry")
    else:
        if model.get("role") == "inference_export":
            errors.append("base_model_is_inference_export_not_training_checkpoint")
        expected = str(model.get("revision") or "")
        if not expected:
            errors.append("base_model_revision_not_pinned")
        elif str(config.get("base_revision") or "") != expected:
            errors.append("base_revision_does_not_match_registry")
    if config.get("dataset_license_accepted") is not True:
        errors.append("dataset_license_must_be_explicitly_accepted")
    max_seq = config.get("max_seq_length")
    if not isinstance(max_seq, int) or not 256 <= max_seq <= 8192:
        errors.append("max_seq_length_out_of_range")
    lora = config.get("lora") if isinstance(config.get("lora"), dict) else {}
    if not isinstance(lora.get("r"), int) or not 4 <= lora["r"] <= 128:
        errors.append("lora_r_out_of_range")
    if not isinstance(lora.get("alpha"), (int, float)) or lora["alpha"] <= 0:
        errors.append("lora_alpha_invalid")
    targets = lora.get("target_modules")
    if not isinstance(targets, list) or not targets:
        errors.append("lora_target_modules_required")
    training = config.get("training") if isinstance(config.get("training"), dict) else {}
    lr = training.get("learning_rate")
    if not isinstance(lr, (int, float)) or not 0 < lr <= 1e-2:
        errors.append("learning_rate_out_of_range")
    epochs = training.get("epochs")
    if not isinstance(epochs, (int, float)) or not 0.1 <= epochs <= 10:
        errors.append("epochs_out_of_range")
    for key in ("batch_size", "gradient_accumulation_steps", "logging_steps", "eval_steps", "save_steps"):
        value = training.get(key)
        if not isinstance(value, int) or value < 1:
            errors.append(f"{key}_invalid")
    warmup = training.get("warmup_ratio")
    if not isinstance(warmup, (int, float)) or not 0 <= warmup <= 1:
        errors.append("warmup_ratio_out_of_range")
    if not isinstance(training.get("gradient_checkpointing"), bool):
        errors.append("gradient_checkpointing_must_be_boolean")
    seed = training.get("seed")
    if not isinstance(seed, int) or seed < 0:
        errors.append("seed_must_be_non_negative_integer")
    output_dir = str(config.get("output_dir") or "")
    if not output_dir:
        errors.append("output_dir_required")
    else:
        target = (ROOT / output_dir).resolve() if not Path(output_dir).is_absolute() else Path(output_dir).resolve()
        artifacts_root = (ROOT / "artifacts").resolve()
        try:
            target.relative_to(artifacts_root)
        except ValueError:
            errors.append("output_dir_must_be_inside_training_artifacts")
    return {"valid": not errors, "errors": errors, "config": config}
