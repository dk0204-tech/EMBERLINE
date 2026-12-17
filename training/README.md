# Emberline Model Forge — training workspace

This folder is the isolated Model Forge tooling for dataset preparation, Unsloth QLoRA supervised fine-tuning (SFT), Evaluation Lab and artifact metadata. It is **not** imported by the production FastAPI backend and none of its training dependencies belong in the backend image.

## What this workspace does and does not do

- Validates licensed datasets (structure, roles, chat shape, duplicate and near-duplicate rows, PII, script mix, group-aware splits) with shared pure helpers from `backend/app/services/forge_datasets.py`.
- Produces reproducible split files, manifests, hashes and a benchmark report.
- Provides an Unsloth + TRL SFT script for an **external GPU host**.
- Records run manifests, real training logs, checksums, model cards and evaluation reports.
- Never starts GPU training automatically, never downloads weights during validation, never trains on private conversations or documents by default and never uploads or promotes a model automatically.
- Never stores model binaries in PostgreSQL or in Git. Only metadata and checksums go to the registry.

## Hardware and environment requirements

Training requires a separate Linux GPU environment:

| Requirement | Minimum |
| --- | --- |
| Python | 3.10–3.12 (`>=3.10,<3.13`) |
| GPU | NVIDIA CUDA GPU |
| VRAM | 8 GB minimum; 16 GB or more recommended for 4-bit QLoRA on Qwen3-4B |
| RAM | 16 GB |
| Free disk | 15 GB |
| Libraries | `unsloth`, `torch` (CUDA wheel), `transformers`, `trl`, `peft`, `datasets`, `accelerate`, `bitsandbytes` |

Candidate pins are in `requirements/train.txt` (checked 2026-12-16). They were **not installed or executed on the development laptop** because it has no CUDA GPU. Install a CUDA-enabled PyTorch wheel for the target GPU and resolver-check pins on that host. Record the actual installed versions in the run manifest.

**Do not run `pip install -r training/requirements/train.txt` in the production backend environment.**

## Quick start

Run these commands from the repository root (Git Bash on Windows):

```bash
# 1. Inspect verified base models and pinned revisions
python training/scripts/forge.py list-base-models

# 2. Validate a licensed JSONL dataset
python training/scripts/forge.py validate-dataset \
  --file training/datasets/raw/example.jsonl \
  --source "Internal authored examples" \
  --license apache-2.0 \
  --license-url https://www.apache.org/licenses/LICENSE-2.0 \
  --license-confirmed \
  --redact-pii

# 3. Prepare split files and a manifest (data is written under training/datasets/)
python training/scripts/forge.py prepare-dataset \
  --file training/datasets/raw/example.jsonl \
  --name "Example SFT v1" \
  --source "Internal authored examples" \
  --license apache-2.0 \
  --license-url https://www.apache.org/licenses/LICENSE-2.0 \
  --license-confirmed \
  --redact-pii \
  --version 1

# 4. Check hardware and training dependencies (no downloads)
python training/scripts/forge.py check-hardware

# 5. Validate the training configuration
python training/scripts/forge.py validate-config \
  --config training/configs/sft_qwen3_4b_qlora.json
```

`check-hardware` exits with code 2 when the machine is unsuitable. On this laptop it reports `no_cuda_gpu_detected`, `cuda_not_available`, `python_version_unsupported_for_training_stack`, missing training libraries and other reasons.

## Launching training (external GPU host only)

Training starts only with an explicit confirmation flag. Without it, both `forge.py launch-train` and `scripts/train_sft.py` refuse and exit with code 2.

```bash
python training/scripts/forge.py launch-train \
  --config training/configs/sft_qwen3_4b_qlora.json \
  --dataset-dir training/datasets/processed/<prepared-dataset> \
  --run-id dk_delta-sft-candidate-v0 \
  --confirm-gpu-training
```

Before loading any model, the launcher checks the configuration, hardware, dataset manifest (`--allow-missing-manifest` is an explicit override) and training rows. Loss curves and metrics come only from real TRL trainer logs; missing values are shown as not recorded. The run directory is `training/artifacts/<run_id>/` with `run.json`, `metrics.json` and `events.jsonl`.

## Evaluation Lab

```bash
# Offline benchmark integrity check only (never measures accuracy)
python training/scripts/forge.py evaluate-run --run-id <run_id>

# Explicit live evaluation on a machine with the model/adapter available
python training/scripts/forge.py evaluate-run \
  --run-id <run_id> \
  --live --confirm-live \
  --adapter-path training/artifacts/<run_id>/adapter \
  --output training/reports/<run_id>-evaluation.json

# Compare base and candidate reports and flag regressions
python training/scripts/forge.py compare \
  --base training/reports/<base>.json \
  --candidate training/reports/<candidate>.json
```

The benchmark is `evaluations/benchmark_v1.jsonl` (10 versioned cases across instruction following, factual response quality, reasoning, code comprehension, structured output, summarization, long-context extraction, refusal correctness and formatting consistency). Offline mode validates structure only and sets `accuracy_measured: false`. Live evaluation stores case IDs and scores, not private prompts.

## Artifact metadata and promotion

Training writes local adapter files and a model card, but it does **not** upload weights or replace any curated `dk_*` model. To build checksums/model cards and, if you choose, register metadata with the backend:

```bash
python training/scripts/forge.py export-adapter --run-id <run_id> --adapter-path training/artifacts/<run_id>/adapter

python training/scripts/forge.py register-artifact \
  --run-id <run_id> \
  --artifact-path training/artifacts/<run_id>/adapter \
  --identity emberline:dk_delta-sft-candidate \
  --version 0.1.0 \
  --license apache-2.0 --license-verified --validated \
  --inference-format adapter --runtime-compatible
```

Add `--api-url http://127.0.0.1:8000` and a backend user token only when you want to register metadata through the API. Registration is not promotion. Promotion requires explicit confirmation in the Forge UI/API and is blocked unless the artifact is validated, licence-verified, lineage-complete, evaluated without critical regressions, inference-format compatible and has a complete model card.

## License and data rules

- Only use data with a confirmed licence and recorded source. Allowed examples include Apache-2.0, MIT, BSD, CC-BY/CC-BY-SA, CC0, OpenRAIL and explicitly confirmed custom licences with a URL.
- Unknown, unlicensed or unconfirmed datasets are rejected.
- Private user conversations and documents are not eligible training data. There is no automatic export from Emberline accounts to training.
- PII detection runs on every dataset. Redact PII when the data will leave your control.
- The base model registry is in `configs/base_models.json`; the candidate and alternatives are documented in `docs/PHASE_11_BASE_MODEL_RESEARCH.md`.

## Tests

```bash
cd training && python -m pytest -q
```

These tests use CPU-only fakes and temporary directories. They do not prove real GPU training, live model download or live inference quality.

## Current status on the development laptop

- Dataset validation/preparation, config validation, benchmark structure/scoring/comparison, model-card checks and CLI safety guards are implemented and tested (7 tests pass).
- Hardware check correctly fails on this laptop: no CUDA GPU, Python 3.14 is outside the supported training range and the training stack is not installed.
- Unsloth fine-tuning, live candidate evaluation and real artifact export are **blocked** until an external CUDA GPU environment is available.
