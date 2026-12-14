"""Browser-local ONNX catalogue tests. All Hub HTTP is mocked."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.services.local_catalogue import LocalModelCatalogue

REPO = "org/Tiny-ONNX"
SHA = "a" * 40

CONFIG = {
    "architectures": ["Qwen2ForCausalLM"],
    "model_type": "qwen2",
    "max_position_embeddings": 32768,
}
TREE = [
    {"type": "file", "path": "config.json", "size": 1_000},
    {"type": "file", "path": "tokenizer.json", "size": 5_000},
    {"type": "file", "path": "tokenizer_config.json", "size": 500},
    {"type": "file", "path": "generation_config.json", "size": 100},
    {"type": "file", "path": "onnx/model_q4.onnx", "size": 10_000},
    {"type": "file", "path": "onnx/model_q8.onnx", "size": 20_000},
    {"type": "file", "path": "README.md", "size": 300},
]


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        hf_token="",
        database_url="",
        hub_cache_ttl_seconds=300,
        hub_request_timeout_seconds=5,
        hub_rate_limit_per_minute=30,
    )
    values.update(overrides)
    return Settings(**values)


def model_payload(**overrides):
    payload = {
        "id": REPO,
        "author": "org",
        "pipeline_tag": "text-generation",
        "library_name": "transformers.js",
        "tags": ["onnx", "transformers.js", "license:apache-2.0"],
        "downloads": 900,
        "likes": 12,
        "lastModified": "2026-01-01T00:00:00.000Z",
        "gated": False,
        "sha": SHA,
        "safetensors": {"total": 500_000_000},
        "cardData": {"license": "apache-2.0"},
    }
    payload.update(overrides)
    return payload


class LocalHub:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.list_payload = [model_payload()]
        self.detail_payload = model_payload()
        self.tree = TREE
        self.config = CONFIG
        self.list_status = 200
        self.detail_status = 200

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == "/api/models":
            return httpx.Response(self.list_status, json=self.list_payload)
        if path.startswith("/api/models/") and "/tree/" in path:
            return httpx.Response(200, json=self.tree)
        if path.endswith("/config.json"):
            return httpx.Response(200, json=self.config)
        if path.startswith("/api/models/"):
            if self.detail_status != 200:
                return httpx.Response(self.detail_status, json={"error": "not found"})
            return httpx.Response(200, json=self.detail_payload)
        return httpx.Response(404)

    def service(self, s: Settings | None = None) -> LocalModelCatalogue:
        return LocalModelCatalogue(
            s or settings(),
            client=httpx.AsyncClient(transport=httpx.MockTransport(self)),
        )


async def test_ready_model_has_pinned_revision_and_sizes() -> None:
    hub = LocalHub()
    result = await hub.service().discover()
    item = result["items"][0]
    assert item["compatibility"] == "LOCAL_READY"
    assert item["installable"] is True
    assert item["revision"] == SHA
    assert item["revision_short"] == SHA[:12]
    assert item["architecture"] == "Qwen2ForCausalLM"
    assert item["context_length"] == 32768
    assert [q["name"] for q in item["quantizations"]] == ["q4", "q8"]
    assert item["quantizations"][0]["download_bytes"] == 16_600
    assert item["required_files"] == [
        {"path": "config.json", "size_bytes": 1_000},
        {"path": "tokenizer.json", "size_bytes": 5_000},
        {"path": "tokenizer_config.json", "size_bytes": 500},
    ]


async def test_custom_code_is_never_installable() -> None:
    hub = LocalHub()
    hub.tree = TREE + [{"type": "file", "path": "modeling_custom.py", "size": 10}]
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "UNSUPPORTED"
    assert detail["model"]["installable"] is False
    assert "custom Python code" in detail["model"]["reasons"][0]


async def test_auto_map_is_unsupported() -> None:
    hub = LocalHub()
    hub.config = {**CONFIG, "auto_map": {"AutoModel": "model.Custom"}}
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "UNSUPPORTED"
    assert detail["model"]["custom_code_required"] is True


async def test_missing_tokenizer_is_candidate_not_ready() -> None:
    hub = LocalHub()
    hub.tree = [entry for entry in TREE if entry["path"] not in {"tokenizer.json"}]
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"
    assert detail["model"]["installable"] is False


async def test_missing_onnx_is_candidate() -> None:
    hub = LocalHub()
    hub.tree = [entry for entry in TREE if not entry["path"].endswith(".onnx")]
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"
    assert "ONNX" in detail["model"]["reasons"][0]


async def test_short_revision_is_not_installable() -> None:
    hub = LocalHub()
    hub.detail_payload = model_payload(sha="abc123")
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "UNKNOWN"
    assert detail["model"]["installable"] is False
    assert "SHA" in detail["model"]["reasons"][0]


async def test_gated_model_is_not_installable() -> None:
    hub = LocalHub()
    hub.detail_payload = model_payload(gated=True)
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "GATED"
    assert detail["model"]["installable"] is False


async def test_unverified_architecture_is_candidate() -> None:
    hub = LocalHub()
    hub.config = {"architectures": ["WhisperForConditionalGeneration"], "model_type": "whisper"}
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"
    assert detail["model"]["installable"] is False


async def test_unknown_quantization_is_compatible_not_ready() -> None:
    hub = LocalHub()
    hub.tree = [entry for entry in TREE if "model_q" not in entry["path"]]
    hub.tree.append({"type": "file", "path": "onnx/model.onnx", "size": 10_000})
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"


async def test_filters_and_size_sort() -> None:
    hub = LocalHub()
    service = hub.service()
    by_size = await service.discover(sort="size")
    assert by_size["items"][0]["id"] == REPO
    assert by_size["filters"]["sort"] == "size"
    one_megabyte = await service.discover(max_size_mb=1)
    assert one_megabyte["items"][0]["id"] == REPO


async def test_invalid_input_is_rejected() -> None:
    service = LocalHub().service()
    with pytest.raises(AppError):
        await service.discover(q="bad!search")
    with pytest.raises(AppError):
        await service.discover(quantization="../../model")
    with pytest.raises(AppError):
        await service.discover(sort="arbitrary")
    with pytest.raises(AppError):
        await service.detail("https://evil.example/model")


async def test_requests_use_only_fixed_hub_hosts() -> None:
    hub = LocalHub()
    await hub.service().detail(REPO)
    assert hub.calls
    assert {request.url.host for request in hub.calls} == {"huggingface.co"}
    assert all(request.url.path.startswith(("/api/models", f"/{REPO}/raw")) for request in hub.calls)
    assert all("evil" not in str(request.url) for request in hub.calls)


async def test_detail_not_found() -> None:
    hub = LocalHub()
    hub.detail_status = 404
    with pytest.raises(AppError) as error:
        await hub.service().detail("org/missing")
    assert error.value.code == "model_not_found"


async def test_encoder_decoder_architecture_is_not_ready() -> None:
    hub = LocalHub()
    hub.config = {"architectures": ["T5ForConditionalGeneration"], "model_type": "t5"}
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"
    assert detail["model"]["installable"] is False


async def test_text2text_task_is_unsupported() -> None:
    hub = LocalHub()
    hub.detail_payload = model_payload(pipeline_tag="text2text-generation")
    detail = await hub.service().detail(REPO)
    assert detail["model"]["compatibility"] == "UNSUPPORTED"


async def test_non_model_onnx_path_is_ignored() -> None:
    hub = LocalHub()
    hub.tree = [
        entry for entry in TREE if not entry["path"].endswith(".onnx")
    ] + [{"type": "file", "path": "cv/yolo_int8.onnx", "size": 10_000}]
    detail = await hub.service().detail(REPO)
    assert detail["model"]["quantizations"] == []
    assert detail["model"]["compatibility"] == "LOCAL_CANDIDATE"
