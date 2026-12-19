"""Phase 11.1 safety tests for training paths, run ids and live-evaluation guards."""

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
from forge_kit.evaluate import live_evaluate  # noqa: E402
from forge_kit.runs import ensure_within, runs_dir, validate_run_id  # noqa: E402

QWEN3 = "Qwen/Qwen3-4B-Instruct-2507"
REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"


def _run_cli(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=str(TRAINING_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _write_test_run(run_id: str) -> Path:
    directory = runs_dir() / run_id
    directory.mkdir(parents=True, exist_ok=True)
    record = {
        "run_id": run_id,
        "name": "Audit test run",
        "base_model": QWEN3,
        "base_revision": REVISION,
        "dataset_hash": "d" * 64,
        "config": {"method": "qlora_sft", "training": {"epochs": 1, "seed": 42}},
        "hardware": {"gpu": "none"},
        "library_versions": {},
        "status": "completed",
        "validation_metrics": {"eval_loss": 0.5},
    }
    (directory / "run.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return directory


def test_run_id_and_path_helpers_block_traversal(tmp_path: Path) -> None:
    assert validate_run_id("dk_delta-v0.1_test") == "dk_delta-v0.1_test"
    for bad in ("", "..", "../escape", "a/b", "a\\b", ".hidden", "-start", "x" * 81):
        with pytest.raises(ValueError):
            validate_run_id(bad)

    approved = tmp_path / "artifacts"
    approved.mkdir()
    inside = approved / "run" / "adapter"
    inside.mkdir(parents=True)
    assert ensure_within(inside, approved) == inside.resolve()
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        ensure_within(outside, approved)
    with pytest.raises(ValueError):
        ensure_within(approved / ".." / "outside.txt", approved)
    with pytest.raises(ValueError):
        ensure_within(approved / "../outside.txt", approved)


def test_live_evaluate_validates_registry_and_adapter_before_imports(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="model_not_in_verified_registry"):
        live_evaluate(model_path="untrusted/remote-code-model", model_revision=REVISION, base_model=None, adapter_path=None)
    with pytest.raises(RuntimeError, match="inference_export_is_not_a_training_checkpoint"):
        live_evaluate(
            model_path="onnx-community/Qwen2.5-0.5B-Instruct",
            model_revision="",
            base_model=None,
            adapter_path=None,
        )
    with pytest.raises(RuntimeError, match="model_revision_does_not_match_verified_registry"):
        live_evaluate(model_path=QWEN3, model_revision="0" * 40, base_model=None, adapter_path=None)
    with pytest.raises(RuntimeError, match="adapter_path_outside_training_artifacts"):
        live_evaluate(
            model_path=QWEN3,
            model_revision=REVISION,
            base_model=QWEN3,
            adapter_path=str(tmp_path / "outside-adapter"),
        )
    with pytest.raises(RuntimeError, match="adapter_path_not_found"):
        live_evaluate(
            model_path=QWEN3,
            model_revision=REVISION,
            base_model=QWEN3,
            adapter_path=str(ROOT / "artifacts" / "missing-adapter"),
        )


def test_cli_refuses_paths_outside_approved_directories(tmp_path: Path) -> None:
    outside_adapter = tmp_path / "adapter"
    outside_adapter.mkdir()
    (outside_adapter / "weights.bin").write_bytes(b"not real weights")
    refused_export = _run_cli(
        "forge.py", "export-adapter", "--run-id", "audit-export", "--adapter-path", str(outside_adapter)
    )
    assert refused_export.returncode == 2
    assert "must stay inside" in refused_export.stderr

    refused_run_id = _run_cli("forge.py", "evaluate-run", "--run-id", "../escape")
    assert refused_run_id.returncode == 2

    run_dir = _write_test_run("audit-safety-run")
    export_dir = ROOT / "artifacts" / "audit-export-artifact"
    try:
        refused_register = _run_cli(
            "forge.py",
            "register-artifact",
            "--run-id",
            "audit-safety-run",
            "--artifact-path",
            str(outside_adapter),
            "--license",
            "apache-2.0",
        )
        assert refused_register.returncode == 2
        assert "must stay inside" in refused_register.stderr

        refused_output = _run_cli(
            "forge.py",
            "evaluate-run",
            "--run-id",
            "audit-safety-run",
            "--output",
            str(tmp_path / "report.json"),
        )
        assert refused_output.returncode == 2
        assert "must stay inside" in refused_output.stderr

        # A local artifact inside training/artifacts is accepted and uses a
        # non-fetchable local://artifacts/... metadata URI.
        export_dir.mkdir(parents=True, exist_ok=True)
        (export_dir / "adapter_model.safetensors").write_bytes(b"placeholder-not-real-weights")
        registered = _run_cli(
            "forge.py",
            "register-artifact",
            "--run-id",
            "audit-safety-run",
            "--artifact-path",
            "training/artifacts/audit-export-artifact",
            "--license",
            "apache-2.0",
            "--validated",
        )
        assert registered.returncode == 0, registered.stderr
        body = json.loads(registered.stdout)
        assert body["payload"]["artifact_uri"] == "local://artifacts/audit-export-artifact"
        assert len(body["payload"]["checksum_sha256"]) == 64
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)
        shutil.rmtree(export_dir, ignore_errors=True)
        shutil.rmtree(ROOT / "artifacts" / "audit-export", ignore_errors=True)
