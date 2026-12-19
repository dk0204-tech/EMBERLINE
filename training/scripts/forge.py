#!/usr/bin/env python3
"""Emberline Model Forge training CLI.

No training starts on import. Model weights are never downloaded implicitly.
Every expensive or GPU operation requires explicit arguments and confirmation.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

TRAINING_ROOT = Path(__file__).resolve().parents[1]
if str(TRAINING_ROOT) not in sys.path:
    sys.path.insert(0, str(TRAINING_ROOT))

from forge_kit import ROOT  # noqa: E402
from forge_kit.config import base_models, find_base_model, load_json, validate_config  # noqa: E402
from forge_kit.datasets import load_jsonl, prepare_dataset  # noqa: E402
from forge_kit.evaluate import (  # noqa: E402
    benchmark_structure_report,
    compare_evaluations,
    format_report_lines,
    load_benchmark,
)
from forge_kit.hardware import hardware_report  # noqa: E402
from forge_kit.runs import (  # noqa: E402
    checksum_path,
    build_model_card,
    ensure_within,
    list_run_records,
    read_run_record,
    run_dir,
    runs_dir,
    validate_run_id,
)
from app.services.forge_datasets import (  # noqa: E402
    build_quality_report,
    model_card_sections_ok,
)


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def cmd_list_base_models(_: argparse.Namespace) -> int:
    _print_json({"models": base_models(), "verified_at": "2026-12-16"})
    return 0


def cmd_validate_dataset(args: argparse.Namespace) -> int:
    entries = load_jsonl(args.file)
    report = build_quality_report(
        entries,
        license_value=args.license,
        license_url=args.license_url,
        license_confirmed=args.license_confirmed,
        source=args.source,
        redact=args.redact_pii,
    )
    public = {
        key: value
        for key, value in report.items()
        if key not in {"entries", "normalized_entries", "split_indices"}
    }
    _print_json(public)
    return 0 if report["valid"] else 2


def cmd_prepare_dataset(args: argparse.Namespace) -> int:
    try:
        manifest = prepare_dataset(
            jsonl_path=args.file,
            name=args.name,
            source=args.source,
            license_value=args.license,
            license_url=args.license_url,
            license_confirmed=args.license_confirmed,
            redact_pii=args.redact_pii,
            version=args.version,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_json(manifest)
    return 0


def cmd_check_hardware(_: argparse.Namespace) -> int:
    report = hardware_report()
    _print_json(report)
    return 0 if report["verdict"]["suitable"] else 2


def cmd_validate_config(args: argparse.Namespace) -> int:
    result = validate_config(load_json(args.config))
    _print_json(result)
    return 0 if result["valid"] else 2


def cmd_launch_train(args: argparse.Namespace) -> int:
    if not args.confirm_gpu_training:
        print(
            "Refusing to start training without --confirm-gpu-training. "
            "Training is never started automatically.",
            file=sys.stderr,
        )
        return 2
    config = load_json(args.config)
    validation = validate_config(config)
    if not validation["valid"]:
        _print_json(validation)
        return 2
    hardware = hardware_report()
    if not hardware["verdict"]["suitable"]:
        _print_json(hardware["verdict"])
        print("Hardware is not suitable. No weights were downloaded.", file=sys.stderr)
        return 2
    try:
        dataset_dir = ensure_within(args.dataset_dir, ROOT / "datasets", label="dataset directory")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not (dataset_dir / "manifest.json").exists() and not args.allow_missing_manifest:
        print(
            "Dataset manifest.json not found in the dataset directory. "
            "Prepare the dataset with `prepare-dataset` first.",
            file=sys.stderr,
        )
        return 2
    if not (dataset_dir / "train.jsonl").exists():
        print("train.jsonl not found in the dataset directory.", file=sys.stderr)
        return 2
    command = [
        sys.executable,
        str(ROOT / "scripts" / "train_sft.py"),
        "--config",
        str(Path(args.config).resolve()),
        "--dataset-dir",
        str(dataset_dir.resolve()),
        "--confirm-gpu-training",
    ]
    if args.run_id:
        command.extend(["--run-id", args.run_id])
    completed = subprocess.run(command, check=False)
    return completed.returncode


def cmd_list_runs(_: argparse.Namespace) -> int:
    records = list_run_records()
    _print_json(
        [
            {
                "run_id": record.get("run_id"),
                "name": record.get("name"),
                "status": record.get("status"),
                "base_model": record.get("base_model"),
                "created_at": record.get("created_at"),
            }
            for record in records
        ]
    )
    return 0


def cmd_evaluate_run(args: argparse.Namespace) -> int:
    try:
        record = read_run_record(args.run_id)
        report = benchmark_structure_report(args.benchmark)
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    report["run_id"] = record.get("run_id")
    report["run_status"] = record.get("status")
    try:
        if args.live:
            if not args.confirm_live:
                print(
                    "Live evaluation needs --confirm-live. Offline benchmark checks do not measure accuracy.",
                    file=sys.stderr,
                )
                return 2
            adapter_path = None
            if args.adapter_path:
                adapter_path = str(
                    ensure_within(args.adapter_path, ROOT / "artifacts", label="adapter path")
                )
                if not Path(adapter_path).exists():
                    print("Adapter path not found.", file=sys.stderr)
                    return 2
            from forge_kit.evaluate import live_evaluate

            live = live_evaluate(
                model_path=str(record["base_model"]),
                model_revision=str(record.get("base_revision") or "") or None,
                base_model=str(record["base_model"]),
                adapter_path=adapter_path,
                benchmark_path=args.benchmark,
            )
            report = live
            report["run_id"] = record.get("run_id")
        output = (
            ensure_within(args.output, ROOT / "reports", label="evaluation report path")
            if args.output
            else ROOT / "reports" / f"{validate_run_id(str(args.run_id))}-evaluation.json"
        )
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for line in format_report_lines(report):
        print(line)
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    base = json.loads(Path(args.base).read_text(encoding="utf-8"))
    candidate = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    result = compare_evaluations(
        base.get("summary", base), candidate.get("summary", candidate)
    )
    _print_json(result)
    return 0 if result["promotion_eligible"] else 3


def cmd_export_adapter(args: argparse.Namespace) -> int:
    try:
        target_dir = run_dir(args.run_id)
        source = ensure_within(args.adapter_path, ROOT / "artifacts", label="adapter path")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    source = Path(args.adapter_path)
    if not source.exists():
        print(f"Adapter path not found: {source}", file=sys.stderr)
        return 2
    target_dir.mkdir(parents=True, exist_ok=True)
    checksum = checksum_path(source)
    manifest = {
        "run_id": args.run_id,
        "adapter_path": str(source.resolve()),
        "checksum_sha256": checksum,
        "kind": "adapter",
        "note": "Export copies metadata only; copy adapter files to durable artifact storage separately.",
    }
    (target_dir / "adapter-export.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _print_json(manifest)
    return 0


def cmd_register_artifact(args: argparse.Namespace) -> int:
    try:
        record = read_run_record(args.run_id)
        artifact_path = ensure_within(
            args.artifact_path, ROOT / "artifacts", label="artifact path"
        )
        checksum = args.checksum or checksum_path(artifact_path)
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.artifact_uri:
        artifact_uri = args.artifact_uri
    else:
        relative = artifact_path.relative_to((ROOT / "artifacts").resolve()).as_posix()
        artifact_uri = "local://artifacts/" + relative
    identity = args.identity or "emberline:dk_delta-sft-candidate"
    if identity in {"dk_alpha", "dk_beta", "dk_gamma", "dk_delta"}:
        print("A candidate cannot use a curated dk_* identity.", file=sys.stderr)
        return 2
    card = build_model_card({**record, "identity": identity, "version": args.version}, license_name=args.license)
    ok, missing = model_card_sections_ok(card)
    if not ok:
        print(f"Model card incomplete: {missing}", file=sys.stderr)
        return 2
    payload = {
        "experiment_id": args.experiment_id,
        "evaluation_id": args.evaluation_id,
        "identity": identity,
        "kind": args.kind,
        "version": args.version,
        "base_model": record["base_model"],
        "base_revision": record["base_revision"],
        "artifact_uri": artifact_uri,
        "checksum_sha256": checksum,
        "license": args.license,
        "license_verified": args.license_verified,
        "lineage": {
            "base_model": record["base_model"],
            "base_revision": record["base_revision"],
            "run_id": record["run_id"],
            "dataset_hash": record.get("dataset_hash") or "",
            "training_method": record.get("config", {}).get("method", "qlora_sft"),
        },
        "model_card": card,
        "validation_state": "validated" if args.validated else "unvalidated",
        "runtime_compatible": args.runtime_compatible,
        "browser_compatible": args.browser_compatible,
        "inference_format": args.inference_format,
    }
    local_path = run_dir(args.run_id) / "artifact-registry.json"
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if not args.api_url:
        _print_json({"registered_locally": str(local_path), "payload": payload})
        return 0
    token = os.environ.get("EMBERLINE_API_TOKEN", "")
    if not token:
        print("Set EMBERLINE_API_TOKEN to register with the backend API.", file=sys.stderr)
        return 2
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        args.api_url.rstrip("/") + "/api/v1/forge/artifacts",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        print(f"Registration failed with status {exc.code}.", file=sys.stderr)
        return 2
    except urllib.error.URLError:
        print("The backend API is not reachable.", file=sys.stderr)
        return 2
    _print_json(body)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forge",
        description="Emberline Model Forge training CLI (isolated from the production API).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    base = sub.add_parser("list-base-models", help="List verified base models and revisions.")
    base.set_defaults(func=cmd_list_base_models)

    validate = sub.add_parser("validate-dataset", help="Validate JSONL dataset structure, license and PII.")
    validate.add_argument("--file", required=True, help="Path to JSONL file with messages arrays.")
    validate.add_argument("--source", required=True)
    validate.add_argument("--license", required=True)
    validate.add_argument("--license-url", default=None)
    validate.add_argument("--license-confirmed", action="store_true")
    validate.add_argument("--redact-pii", action="store_true")
    validate.set_defaults(func=cmd_validate_dataset)

    prepare = sub.add_parser("prepare-dataset", help="Validate, split and write dataset files and manifest.")
    prepare.add_argument("--file", required=True)
    prepare.add_argument("--name", required=True)
    prepare.add_argument("--source", required=True)
    prepare.add_argument("--license", required=True)
    prepare.add_argument("--license-url", default=None)
    prepare.add_argument("--license-confirmed", action="store_true")
    prepare.add_argument("--redact-pii", action="store_true")
    prepare.add_argument("--version", type=int, default=1)
    prepare.set_defaults(func=cmd_prepare_dataset)

    hardware = sub.add_parser("check-hardware", help="Diagnose GPU, RAM, disk and required libraries.")
    hardware.set_defaults(func=cmd_check_hardware)

    config = sub.add_parser("validate-config", help="Validate a training configuration JSON file.")
    config.add_argument("--config", required=True)
    config.set_defaults(func=cmd_validate_config)

    launch = sub.add_parser("launch-train", help="Explicitly launch a validated QLoRA SFT run on a GPU host.")
    launch.add_argument("--config", required=True)
    launch.add_argument("--dataset-dir", required=True)
    launch.add_argument("--run-id", default=None)
    launch.add_argument("--confirm-gpu-training", action="store_true")
    launch.add_argument("--allow-missing-manifest", action="store_true")
    launch.set_defaults(func=cmd_launch_train)

    runs = sub.add_parser("list-runs", help="List local run records.")
    runs.set_defaults(func=cmd_list_runs)

    evaluate = sub.add_parser("evaluate-run", help="Check benchmark integrity or run explicit live evaluation.")
    evaluate.add_argument("--run-id", required=True)
    evaluate.add_argument("--benchmark", default=None)
    evaluate.add_argument("--live", action="store_true")
    evaluate.add_argument("--confirm-live", action="store_true")
    evaluate.add_argument("--adapter-path", default=None)
    evaluate.add_argument("--output", default=None)
    evaluate.set_defaults(func=cmd_evaluate_run)

    compare = sub.add_parser("compare", help="Compare base and candidate evaluation reports and flag regressions.")
    compare.add_argument("--base", required=True)
    compare.add_argument("--candidate", required=True)
    compare.set_defaults(func=cmd_compare)

    export = sub.add_parser("export-adapter", help="Record checksum metadata for an adapter artifact.")
    export.add_argument("--run-id", required=True)
    export.add_argument("--adapter-path", required=True)
    export.set_defaults(func=cmd_export_adapter)

    register = sub.add_parser("register-artifact", help="Build a model card and register artifact metadata.")
    register.add_argument("--run-id", required=True)
    register.add_argument("--artifact-path", required=True)
    register.add_argument("--artifact-uri", default=None, help="Optional metadata URI (s3://, gs://, https:// or local://artifacts/...).")
    register.add_argument("--identity", default="emberline:dk_delta-sft-candidate")
    register.add_argument("--version", default="0.1.0")
    register.add_argument("--kind", default="adapter", choices=["adapter", "merged", "quantized", "onnx", "gguf"])
    register.add_argument("--base-model", default=None)
    register.add_argument("--license", default="apache-2.0")
    register.add_argument("--license-verified", action="store_true")
    register.add_argument("--validated", action="store_true")
    register.add_argument("--inference-format", default="adapter", choices=["adapter", "merged", "onnx", "gguf", "unknown"])
    register.add_argument("--runtime-compatible", action="store_true")
    register.add_argument("--browser-compatible", action="store_true")
    register.add_argument("--checksum", default=None)
    register.add_argument("--experiment-id", default=None)
    register.add_argument("--evaluation-id", default=None)
    register.add_argument("--api-url", default=None, help="Optional backend base URL for explicit registration.")
    register.set_defaults(func=cmd_register_artifact)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
