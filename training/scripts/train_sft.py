#!/usr/bin/env python3
"""Isolated Unsloth + TRL supervised fine-tuning script (LoRA/QLoRA).

This script only runs on an explicit, confirmed GPU environment. It checks
hardware, configuration and dataset provenance before loading any model.
It never downloads weights during validation, never starts on import and
never runs as part of the production backend or CI.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TRAINING_ROOT = Path(__file__).resolve().parents[1]
if str(TRAINING_ROOT) not in sys.path:
    sys.path.insert(0, str(TRAINING_ROOT))

from forge_kit import ROOT  # noqa: E402
from forge_kit.config import load_json, validate_config  # noqa: E402
from forge_kit.datasets import load_jsonl  # noqa: E402
from forge_kit.hardware import hardware_report  # noqa: E402
from forge_kit.runs import (  # noqa: E402
    append_event,
    ensure_within,
    new_run_record,
    validate_run_id,
    write_run_record,
)


class _EventCallback:  # pragma: no cover - requires trl at runtime
    """Writes actual trainer log events; losses come from real training logs."""

    def __init__(self, run_id: str):
        self.run_id = run_id
        self.loss_history: list[dict[str, float]] = []

    def build(self):
        from transformers import TrainerCallback

        callback_self = self

        class Callback(TrainerCallback):
            def on_log(self, args, state, control, logs=None, **kwargs):
                if not logs:
                    return
                entry = {"step": int(state.global_step)}
                for key in ("loss", "eval_loss", "learning_rate"):
                    if key in logs:
                        try:
                            entry[key] = float(logs[key])
                        except (TypeError, ValueError):
                            continue
                if len(entry) > 1:
                    callback_self.loss_history.append(entry)
                    append_event(callback_self.run_id, {"type": "log", **entry})

        return Callback()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run an explicit QLoRA SFT training job.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--confirm-gpu-training", action="store_true")
    args = parser.parse_args(argv)

    if not args.confirm_gpu_training:
        print("Refusing to train without --confirm-gpu-training.", file=sys.stderr)
        return 2
    config = load_json(args.config)
    validation = validate_config(config)
    if not validation["valid"]:
        print(json.dumps(validation, indent=2))
        return 2
    hardware = hardware_report()
    if not hardware["verdict"]["suitable"]:
        print(json.dumps(hardware["verdict"], indent=2))
        print("Hardware is not suitable. Stopped before any model download.", file=sys.stderr)
        return 2

    try:
        dataset_dir = ensure_within(args.dataset_dir, ROOT / "datasets", label="dataset directory")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    train_path = dataset_dir / "train.jsonl"
    if not train_path.exists():
        print("train.jsonl not found.", file=sys.stderr)
        return 2
    train_rows = load_jsonl(train_path)
    if not train_rows:
        print("The training split is empty.", file=sys.stderr)
        return 2
    validation_path = dataset_dir / "validation.jsonl"
    eval_rows = load_jsonl(validation_path) if validation_path.exists() else []

    try:  # Import training stack only after all checks pass.
        import torch  # type: ignore[import-not-found]
        from datasets import Dataset  # type: ignore[import-not-found]
        from trl import SFTConfig, SFTTrainer  # type: ignore[import-not-found]
        from unsloth import FastLanguageModel  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        print(f"Training libraries are unavailable: {type(exc).__name__}", file=sys.stderr)
        return 2

    run_id = args.run_id or f"{config.get('run_name', 'run')}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    try:
        run_id = validate_run_id(run_id)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    record = new_run_record(
        run_id=run_id,
        name=str(config.get("run_name") or run_id),
        base_model=str(config["base_model"]),
        base_revision=str(config["base_revision"]),
        dataset_hash=manifest.get("content_hash"),
        config=config,
        hardware=hardware["hardware"],
        library_versions=hardware["hardware"].get("library_versions", {}),
    )
    record["dataset_version"] = manifest.get("version")
    write_run_record(record)

    output_dir = (ROOT / str(config["output_dir"])).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    record["status"] = "running"
    record["started_at"] = datetime.now(timezone.utc).isoformat()
    write_run_record(record)
    append_event(run_id, {"type": "started", "base_model": record["base_model"]})

    try:
        # The base model and revision come only from the validated registry.
        # Transformers remote code execution is left disabled (default False).
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=record["base_model"],
            revision=record["base_revision"],
            max_seq_length=int(config["max_seq_length"]),
            load_in_4bit=bool(config.get("load_in_4bit", True)),
            dtype=None,
            trust_remote_code=False,
        )
        if not getattr(tokenizer, "chat_template", None):
            raise RuntimeError("The base model tokenizer has no chat template.")
        lora = config.get("lora") or {}
        model = FastLanguageModel.get_peft_model(
            model,
            r=int(lora.get("r", 16)),
            target_modules=list(lora.get("target_modules") or []),
            lora_alpha=int(lora.get("alpha", 32)),
            lora_dropout=float(lora.get("dropout", 0.0)),
            bias="none",
            use_gradient_checkpointing=(
                "unsloth" if (config.get("training") or {}).get("gradient_checkpointing", True) else False
            ),
            random_state=int((config.get("training") or {}).get("seed", 42)),
        )

        def to_text(row: dict) -> dict:
            return {
                "text": tokenizer.apply_chat_template(
                    row["messages"], tokenize=False, add_generation_prompt=False
                )
            }

        train_dataset = Dataset.from_list([to_text(row) for row in train_rows])
        eval_dataset = None
        if eval_rows:
            eval_dataset = Dataset.from_list([to_text(row) for row in eval_rows])

        training = config.get("training") or {}
        callback = _EventCallback(run_id)
        sft_kwargs = dict(
            output_dir=str(output_dir),
            per_device_train_batch_size=int(training.get("batch_size", 1)),
            gradient_accumulation_steps=int(training.get("gradient_accumulation_steps", 8)),
            learning_rate=float(training.get("learning_rate", 2e-4)),
            num_train_epochs=float(training.get("epochs", 1.0)),
            warmup_ratio=float(training.get("warmup_ratio", 0.03)),
            weight_decay=float(training.get("weight_decay", 0.01)),
            lr_scheduler_type=str(training.get("lr_scheduler_type", "cosine")),
            logging_steps=int(training.get("logging_steps", 5)),
            save_steps=int(training.get("save_steps", 100)),
            seed=int(training.get("seed", 42)),
            report_to="none",
            max_length=int(config["max_seq_length"]),
        )
        try:
            sft_config = SFTConfig(**sft_kwargs, eval_strategy="steps" if eval_dataset else "no", eval_steps=int(training.get("eval_steps", 50)))
        except TypeError:
            sft_config = SFTConfig(**sft_kwargs)
        trainer = SFTTrainer(
            model=model,
            tokenizer=tokenizer,
            train_dataset=train_dataset,
            eval_dataset=eval_dataset,
            args=sft_config,
            dataset_text_field="text",
            max_seq_length=int(config["max_seq_length"]),
            callbacks=[callback.build()],
        )
        trainer.train()
        adapter_dir = output_dir / "adapter"
        trainer.save_model(str(adapter_dir))
        tokenizer.save_pretrained(str(adapter_dir))
        metrics = trainer.evaluate() if eval_dataset is not None else None
        record["checkpoint_paths"] = [str(path) for path in sorted(output_dir.glob("checkpoint-*"))]
        record["loss_history"] = callback.loss_history
        record["validation_metrics"] = metrics
        record["status"] = "completed"
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_run_record(record)
        append_event(run_id, {"type": "completed", "adapter_dir": str(adapter_dir)})
        print(json.dumps({"run_id": run_id, "status": "completed", "adapter_dir": str(adapter_dir)}))
        return 0
    except Exception as exc:  # noqa: BLE001
        record["status"] = "failed"
        record["error"] = f"{type(exc).__name__}: {exc}"[:2000]
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_run_record(record)
        append_event(run_id, {"type": "failed", "error": type(exc).__name__})
        print(f"Training failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
