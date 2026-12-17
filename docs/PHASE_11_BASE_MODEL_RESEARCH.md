# Phase 11 base-model research and licensing

Research snapshot date: **2026-12-16**. Verify licences and repository metadata again before any real training run, because model cards and terms can change.

The machine-readable registry is `training/configs/base_models.json`, mirrored for read-only display by `backend/app/services/forge_base_models.py`. The default training configuration is `training/configs/sft_qwen3_4b_qlora.json`.

## Chosen candidate base model

**Qwen/Qwen3-4B-Instruct-2507** — pinned revision `cdbee75f17c01a7cc42f958dc650907174af0554`.

- Licence: **Apache-2.0**. This permits commercial use, modification and fine-tuning subject to the licence notice requirements.
- Role: `training_candidate`.
- Why this model:
  - It is an instruct model with a native chat template, suitable for SFT with `assistant`/`user`/`system` conversation data.
  - It is not a thinking-only variant, so answers can be evaluated directly.
  - Apache-2.0 avoids the non-commercial restriction of Qwen2.5-3B-Instruct.
  - Unsloth publishes a Qwen3-4B-Instruct-2507 fine-tuning notebook that uses SFTTrainer and 4-bit loading.
- It is **not** the source of the existing browser-local `dk_delta` ONNX export. A fine-tuned candidate is a new `emberline:...` identity; it does not replace `dk_alpha`, `dk_beta`, `dk_gamma` or `dk_delta`.
- It has not been downloaded, trained or evaluated on this laptop (no CUDA GPU and Python 3.14 is outside the training stack range).

## Alternatives considered

| Model | Pinned revision | Licence | Role | Notes |
| --- | --- | --- | --- | --- |
| `Qwen/Qwen2.5-3B-Instruct` | `aa8e72537993ba99e69dfaafa59ed015b17504d1` | Qwen Research License (`qwen-research`) | `alternative` | The Qwen Research License restricts use to non-commercial purposes unless a separate commercial licence is obtained. Not chosen as the default candidate. Unsloth support for this exact repository was not independently confirmed. |
| `Qwen/Qwen2.5-0.5B-Instruct` | `7ae557604adf67be50417f59c2c2f167def9a775` | Apache-2.0 | `small_alternative` | Very small instruct model. Likely source family for browser-local ONNX exports, but this repository is a PyTorch checkpoint, not the ONNX conversion. Unsloth support for this exact repository was not independently confirmed. |
| `onnx-community/Qwen2.5-0.5B-Instruct` | not pinned (inference export) | Apache-2.0 | `inference_export` | ONNX conversion for inference only. It is **not** a valid training checkpoint. Configuration validation rejects it with `base_model_is_inference_export_not_training_checkpoint`. |

## Training stack research

Candidate pins live in `training/requirements/train.txt` and `training/pyproject.toml`:

- `unsloth==2026.12.9`
- `torch==2.7.0` (CUDA wheel required on the GPU host)
- `transformers==4.57.6`
- `trl==0.22.2`
- `peft==0.18.0`
- `datasets==3.6.0`
- `accelerate==1.9.0`
- `bitsandbytes==0.46.1`

Compatibility notes recorded on 2026-12-16:

- Unsloth 2026.12.9 package metadata lists `transformers >=4.52.4, <=5.18.0` and `trl >=0.18.2, <=1.20.0` (excluding 0.19.0).
- The Unsloth Qwen3 4B Instruct notebook uses `transformers 4.57.6` and `trl 0.22.2`, inside those ranges.
- The remaining pins are candidate versions from PyPI on that date. They were not resolver-checked or installed here, and must be smoke-tested on the target NVIDIA GPU host. Record the real installed versions in the run manifest.

These dependencies are isolated from the production backend. Do not add them to `backend/requirements.txt`, the Docker image or Render.

## Method and constraints

- Method: **QLoRA supervised fine-tuning (SFT)** only. The validator rejects other methods (for example GRPO).
- The configuration defaults to 4-bit loading, LoRA rank 16 with alpha 32, 1 epoch, learning rate 2e-4, batch size 1, gradient accumulation 8, max sequence length 2048, gradient checkpointing and seed 42. These are initial candidate values, not tuned results.
- Output directories must resolve inside `training/artifacts/`; path traversal is rejected.
- Dataset licence acceptance must be explicit (`"dataset_license_accepted": true`).
- No private conversations, account exports or unlicensed data are used by default. Dataset tools only read an explicitly provided JSONL file with source and licence metadata.
- Training only launches with `--confirm-gpu-training` after hardware, configuration and dataset checks pass.
- `dk_alpha`, `dk_beta`, `dk_gamma` and `dk_delta` remain unchanged. Candidates use identities like `emberline:dk_delta-sft-candidate` and need explicit evaluation and promotion approval.

## Verification links

- Qwen3-4B-Instruct-2507: <https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507>
- Qwen2.5-3B-Instruct: <https://huggingface.co/Qwen/Qwen2.5-3B-Instruct>
- Qwen2.5-0.5B-Instruct: <https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct>
- Qwen2.5-0.5B-Instruct ONNX conversion: <https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct>
- Unsloth repository and notebooks: <https://github.com/unslothai/unsloth>
- TRL documentation: <https://huggingface.co/docs/trl>

This document records a dated research snapshot and architectural decisions. It does not claim a successful training run.
