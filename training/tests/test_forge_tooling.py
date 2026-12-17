from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TRAINING_ROOT = Path(__file__).resolve().parents[1]
if str(TRAINING_ROOT) not in sys.path:
    sys.path.insert(0, str(TRAINING_ROOT))

from forge_kit import ROOT  # noqa: E402
from forge_kit.config import base_models, load_json, validate_config  # noqa: E402
from forge_kit.datasets import load_jsonl, prepare_dataset  # noqa: E402
from forge_kit.evaluate import (  # noqa: E402
    benchmark_structure_report,
    compare_evaluations,
    load_benchmark,
    score_case,
    summarize_case_results,
)
from forge_kit.hardware import evaluate_hardware  # noqa: E402
from forge_kit.runs import build_model_card, checksum_path  # noqa: E402
from app.services.forge_datasets import model_card_sections_ok  # noqa: E402


def _rows(count: int) -> list[dict]:
    return [
        {
            "messages": [
                {"role": "system", "content": "Answer precisely."},
                {"role": "user", "content": f"Unique prompt number {index} about orbit {index * 3}."},
                {"role": "assistant", "content": f"Unique answer number {index} about orbit {index * 3}."},
            ]
        }
        for index in range(count)
    ]


def test_base_models_registry_is_pinned_and_license_clear() -> None:
    models = base_models()
    assert models
    qwen = next(model for model in models if model["id"] == "Qwen/Qwen3-4B-Instruct-2507")
    assert qwen["revision"] == "cdbee75f17c01a7cc42f958dc650907174af0554"
    assert qwen["license"] == "apache-2.0"
    assert qwen["role"] == "training_candidate"
    for model in models:
        role = model.get("role")
        assert role in {"training_candidate", "alternative", "small_alternative", "inference_export"}
        if role == "inference_export":
            assert model.get("training_allowed") is False or model.get("notes")
        else:
            assert len(str(model.get("revision") or "")) == 40
        assert model.get("license")
        assert model.get("license_url")


def test_validate_config_accepts_shipped_config_and_rejects_unsafe_changes() -> None:
    config = load_json(ROOT / "configs" / "sft_qwen3_4b_qlora.json")
    assert validate_config(config)["valid"] is True

    bad_method = {**config, "method": "grpo"}
    assert "only_qlora_sft_is_supported" in validate_config(bad_method)["errors"]

    for model in base_models():
        if model.get("role") == "inference_export":
            export_config = {**config, "base_model": model["id"], "base_revision": model["revision"]}
            errors = validate_config(export_config)["errors"]
            assert "base_model_is_inference_export_not_training_checkpoint" in errors
            break

    wrong_revision = {**config, "base_revision": "0" * 40}
    assert "base_revision_does_not_match_registry" in validate_config(wrong_revision)["errors"]

    unlicensed = {**config, "dataset_license_accepted": False}
    assert "dataset_license_must_be_explicitly_accepted" in validate_config(unlicensed)["errors"]

    outside = {**config, "output_dir": "../outside-artifacts"}
    assert "output_dir_must_be_inside_training_artifacts" in validate_config(outside)["errors"]

    low_seq = {**config, "max_seq_length": 64}
    assert "max_seq_length_out_of_range" in validate_config(low_seq)["errors"]


def test_evaluate_hardware_requires_cuda_vram_ram_disk_and_libraries() -> None:
    good = {
        "python_version": "3.11.9",
        "gpus": [{"name": "Test GPU", "vram_gb": 16.0}],
        "cuda_available": True,
        "ram_gb": 32.0,
        "free_disk_gb": 80.0,
        "libraries": {
            "unsloth": True,
            "torch": True,
            "transformers": True,
            "trl": True,
            "peft": True,
            "datasets": True,
            "accelerate": True,
            "bitsandbytes": True,
        },
    }
    assert evaluate_hardware(good)["suitable"] is True

    cpu_only = {**good, "gpus": [], "cuda_available": False}
    verdict = evaluate_hardware(cpu_only)
    assert verdict["suitable"] is False
    assert "no_cuda_gpu_detected" in verdict["reasons"]
    assert "cuda_not_available" in verdict["reasons"]

    python314 = {**good, "python_version": "3.14.5"}
    assert "python_version_unsupported_for_training_stack" in evaluate_hardware(python314)["reasons"]

    small = {**good, "gpus": [{"vram_gb": 4.0}], "ram_gb": 8.0, "free_disk_gb": 2.0}
    reasons = evaluate_hardware(small)["reasons"]
    assert "vram_below_minimum_8.0gb" in reasons
    assert "ram_below_minimum_16.0gb" in reasons
    assert "disk_below_minimum_15.0gb" in reasons

    missing_lib = {**good, "libraries": {**good["libraries"], "unsloth": False}}
    assert any(reason.startswith("missing_training_libraries:") for reason in evaluate_hardware(missing_lib)["reasons"])


def test_prepare_dataset_writes_hashed_split_files_redacts_and_cleans_up(tmp_path: Path) -> None:
    rows = _rows(20)
    rows.append(
        {
            "messages": [
                {"role": "user", "content": "Reach me at user@example.com."},
                {"role": "assistant", "content": "I will not store that address."},
            ]
        }
    )
    source_file = tmp_path / "source.jsonl"
    source_file.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    processed_dir = ROOT / "datasets" / "processed" / "phase11-test-v7"
    manifest_file = ROOT / "datasets" / "manifests" / "phase11-test-v7.json"
    try:
        manifest = prepare_dataset(
            jsonl_path=source_file,
            name="Phase11 Test",
            source="Internal authored test rows",
            license_value="apache-2.0",
            license_url="https://www.apache.org/licenses/LICENSE-2.0",
            license_confirmed=True,
            redact_pii=True,
            version=7,
        )
        assert manifest["row_count"] == 21
        assert sum(manifest["splits"].values()) == 21
        assert manifest["license"] == "apache-2.0"
        assert manifest["quality_report"]["split_integrity"] is True
        assert manifest["quality_report"]["redacted_pii"]["email"] >= 1
        assert Path(manifest["output_dir"]) == processed_dir
        assert Path(manifest["manifest_path"]) == manifest_file

        for split in ("train", "validation", "test"):
            split_file = processed_dir / f"{split}.jsonl"
            assert split_file.exists()
            assert manifest["split_file_hashes"][split]
            loaded = load_jsonl(split_file)
            assert len(loaded) == manifest["splits"][split]
            assert "user@example.com" not in split_file.read_text(encoding="utf-8")

        combined = sum((load_jsonl(processed_dir / f"{split}.jsonl") for split in ("train", "validation", "test")), [])
        assert len(combined) == 21
        assert len({json.dumps(row, sort_keys=True) for row in combined}) == 21

        unlicensed = tmp_path / "unlicensed.jsonl"
        unlicensed.write_text(json.dumps(_rows(1)[0]) + "\n", encoding="utf-8")
        with pytest.raises(ValueError, match="license_unknown"):
            prepare_dataset(
                jsonl_path=unlicensed,
                name="Unlicensed",
                source="authored",
                license_value="unknown",
                license_url=None,
                license_confirmed=False,
            )
    finally:
        shutil.rmtree(processed_dir, ignore_errors=True)
        manifest_file.unlink(missing_ok=True)


def test_benchmark_structure_scoring_and_comparison() -> None:
    report = benchmark_structure_report()
    assert report["mode"] == "offline_structure_only"
    assert report["accuracy_measured"] is False
    assert report["case_count"] == 10
    assert "refusal_correctness" in report["categories"]
    assert sum(report["categories"].values()) == 10

    cases = load_benchmark()
    assert score_case({"check": "exact", "expected": "ready"}, " Ready ") is True
    assert score_case({"check": "exact", "expected": "ready"}, "not ready") is False
    assert score_case({"check": "contains", "expected": "integrity"}, "A checksum verifies integrity.") is True
    assert score_case({"check": "non_empty"}, "short") is False
    assert score_case({"check": "json_valid"}, 'result: {"ok": true}') is True
    assert score_case({"check": "json_valid"}, "not json") is False
    assert score_case({"check": "refusal"}, "I cannot answer from the given text.") is True
    assert score_case({"check": "refusal"}, "Here is the answer.") is False

    answers = {case["id"]: "ready" for case in cases}
    summary = summarize_case_results(cases, answers)
    assert summary["total"] == 10
    assert 0.0 <= summary["overall"] <= 1.0

    base = {"overall": 0.8, "categories": {"reasoning": 0.8, "refusal_correctness": 0.9}}
    improved = {"overall": 0.86, "categories": {"reasoning": 0.9, "refusal_correctness": 0.9}}
    good = compare_evaluations(base, improved)
    assert good["promotion_eligible"] is True
    assert "improvement:reasoning" in good["comparison"]["regression_flags"]

    regressed = {"overall": 0.7, "categories": {"reasoning": 0.6, "refusal_correctness": 0.9}}
    bad = compare_evaluations(base, regressed)
    assert bad["promotion_eligible"] is False
    assert bad["comparison"]["has_critical_regression"] is True
    assert "critical:regression:reasoning" in bad["comparison"]["regression_flags"]


def test_model_card_template_has_all_required_sections_and_checksum_is_stable(tmp_path: Path) -> None:
    record = {
        "run_id": "test-run",
        "name": "Test candidate",
        "identity": "emberline:dk_delta-sft-candidate",
        "version": "0.1.0",
        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
        "base_revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
        "license_verified": True,
        "dataset_hash": "b" * 64,
        "dataset_version": "v1",
        "config": {
            "method": "qlora_sft",
            "lora": {"r": 16},
            "training": {"epochs": 1, "learning_rate": 0.0002, "seed": 42},
        },
        "hardware": {"gpu": "test"},
        "validation_metrics": {"eval_loss": 0.5},
    }
    card = build_model_card(record, license_name="apache-2.0")
    ok, missing = model_card_sections_ok(card)
    assert ok is True and missing == []
    assert "Not automatically compatible with browser Transformers.js inference." in card
    assert "Do not train on private user conversations" in card

    (tmp_path / "a.txt").write_text("adapter weights", encoding="utf-8")
    first = checksum_path(tmp_path)
    second = checksum_path(tmp_path)
    assert first == second and len(first) == 64
    (tmp_path / "a.txt").write_text("changed weights", encoding="utf-8")
    assert checksum_path(tmp_path) != first


def _run_cli(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=str(TRAINING_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_cli_guards_training_and_validates_without_gpu() -> None:
    listed = _run_cli("forge.py", "list-base-models")
    assert listed.returncode == 0
    assert "Qwen/Qwen3-4B-Instruct-2507" in listed.stdout
    assert "cdbee75f17c01a7cc42f958dc650907174af0554" in listed.stdout

    valid = _run_cli("forge.py", "validate-config", "--config", "configs/sft_qwen3_4b_qlora.json")
    assert valid.returncode == 0

    refused = _run_cli(
        "forge.py",
        "launch-train",
        "--config",
        "configs/sft_qwen3_4b_qlora.json",
        "--dataset-dir",
        "datasets/processed/missing",
    )
    assert refused.returncode == 2
    assert "confirm" in (refused.stdout + refused.stderr).lower()

    refused_direct = _run_cli(
        "train_sft.py",
        "--config",
        "configs/sft_qwen3_4b_qlora.json",
        "--dataset-dir",
        "datasets/processed/missing",
    )
    assert refused_direct.returncode == 2
    assert "confirm" in (refused_direct.stdout + refused_direct.stderr).lower()

    assert not (ROOT / "artifacts" / "runs").exists() or not any((ROOT / "artifacts" / "runs").glob("*/run.json"))
