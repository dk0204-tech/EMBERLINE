"""Verified base-model registry for Model Forge.

These values are metadata only. No model is downloaded, loaded or executed by
the production backend. Revisions are pinned to make training reproducible.
Values match training/configs/base_models.json (checked by tests).
"""

from __future__ import annotations

BASE_MODELS: list[dict[str, object]] = [
    {
        "id": "Qwen/Qwen3-4B-Instruct-2507",
        "label": "Qwen3 4B Instruct 2507",
        "revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
        "license": "apache-2.0",
        "license_url": "https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507",
        "parameters": "4.0B",
        "context_length": 262144,
        "architecture": "Qwen3ForCausalLM",
        "tokenizer": "Qwen2TokenizerFast",
        "chat_template": True,
        "unsloth_supported": True,
        "recommended": True,
        "role": "training_candidate",
        "notes": (
            "Non-thinking instruct model with a native chat template. Unsloth publishes a "
            "Qwen3-4B-Instruct-2507 notebook using SFTTrainer and 4-bit loading. Apache-2.0 "
            "permits commercial fine-tuning. Not the source of the dk_delta ONNX export."
        ),
    },
    {
        "id": "Qwen/Qwen2.5-3B-Instruct",
        "label": "Qwen2.5 3B Instruct",
        "revision": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        "license": "qwen-research",
        "license_url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct",
        "parameters": "3.09B",
        "context_length": 32768,
        "architecture": "Qwen2ForCausalLM",
        "tokenizer": "Qwen2TokenizerFast",
        "chat_template": True,
        "unsloth_supported": False,
        "recommended": False,
        "role": "alternative",
        "notes": (
            "Qwen Research License restricts use to non-commercial purposes unless a separate "
            "commercial licence is obtained. Not chosen as the default candidate. Unsloth "
            "support for this exact repository was not independently confirmed."
        ),
    },
    {
        "id": "Qwen/Qwen2.5-0.5B-Instruct",
        "label": "Qwen2.5 0.5B Instruct",
        "revision": "7ae557604adf67be50417f59c2c2f167def9a775",
        "license": "apache-2.0",
        "license_url": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct",
        "parameters": "0.49B",
        "context_length": 32768,
        "architecture": "Qwen2ForCausalLM",
        "tokenizer": "Qwen2TokenizerFast",
        "chat_template": True,
        "unsloth_supported": False,
        "recommended": False,
        "role": "small_alternative",
        "notes": (
            "Very small instruct model. Likely source family for browser-local ONNX exports, "
            "but the ONNX repository itself is an inference conversion, not a training "
            "checkpoint. Unsloth support for this exact repository was not independently confirmed."
        ),
    },
    {
        "id": "onnx-community/Qwen2.5-0.5B-Instruct",
        "label": "Qwen2.5 0.5B Instruct (ONNX conversion)",
        "revision": "",
        "license": "apache-2.0",
        "license_url": "https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct",
        "parameters": "0.49B",
        "context_length": 32768,
        "architecture": "ONNX inference export",
        "tokenizer": "browser Transformers.js",
        "chat_template": True,
        "unsloth_supported": False,
        "recommended": False,
        "role": "inference_export",
        "notes": (
            "ONNX conversion used for browser inference, not an original training checkpoint. "
            "Do not treat this repository as the fine-tuning base without tracing its source."
        ),
    },
]

CURATED_IDENTITIES = ("dk_alpha", "dk_beta", "dk_gamma", "dk_delta")
CANDIDATE_IDENTITY_EXAMPLE = "emberline:dk_delta-sft-candidate"

BROWSER_COMPATIBILITY_NOTE = (
    "A 4B dense LoRA candidate is not directly executable by Transformers.js. A merged, "
    "quantized ONNX export would have to be produced and verified in a real browser "
    "(WebGPU/WASM, memory budget, tokenizer and chat template) before any local download "
    "or execution is offered. Until then the candidate stays hosted/registry-only and "
    "never replaces dk_delta."
)
