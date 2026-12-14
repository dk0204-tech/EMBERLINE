"""Model Hub discovery tests. All Hugging Face HTTP is mocked."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.core.rate_limit import limiter
from app.providers.huggingface import HostedModel
from app.providers.router import ModelRouter
from app.services.model_hub import ModelHubService, extract_cursor

HUB_MODEL = "org/Test-Model"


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
        "id": HUB_MODEL,
        "author": "org",
        "pipeline_tag": "text-generation",
        "library_name": "transformers",
        "tags": ["license:apache-2.0", "text-generation"],
        "downloads": 1200,
        "likes": 34,
        "trendingScore": 12,
        "createdAt": "2025-01-01T00:00:00.000Z",
        "lastModified": "2025-02-01T00:00:00.000Z",
        "gated": False,
        "cardData": {"license": "apache-2.0"},
        "safetensors": {"total": 500_000_000},
        "sha": "abc123",
        "siblings": [{"rfilename": "config.json"}, {"rfilename": "onnx/model.onnx"}],
        "config": {"architectures": ["LlamaForCausalLM"], "model_type": "llama"},
    }
    payload.update(overrides)
    return payload


def router_payload(*providers, model_id=HUB_MODEL):
    return {
        "data": [
            {
                "id": model_id,
                "providers": list(providers)
                or [
                    {
                        "provider": "together",
                        "status": "live",
                        "context_length": 8192,
                        "max_completion_tokens": 2048,
                        "pricing": {"input": 0.1, "output": 0.2},
                        "supported_parameters": ["temperature", "top_p"],
                        "supports_tools": True,
                        "is_free": False,
                    }
                ],
            }
        ]
    }


class Hub:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.list_payload = [model_payload()]
        self.link: str | None = None
        self.detail_payload = model_payload()
        self.router = router_payload()
        self.readme = "---\nlicense: apache-2.0\n---\n# Test Model\n\nA **small** model.\n\n<script>alert(1)</script>\n"
        self.list_status = 200
        self.detail_status = 200

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json=self.router)
        if path == "/api/models":
            headers = {"link": self.link} if self.link else {}
            return httpx.Response(
                self.list_status, json=self.list_payload, headers=headers
            )
        if path.endswith("/raw/main/README.md"):
            return httpx.Response(200, text=self.readme)
        if path.startswith("/api/models/"):
            if self.detail_status != 200:
                return httpx.Response(self.detail_status, json={"error": "failed"})
            return httpx.Response(200, json=self.detail_payload)
        return httpx.Response(404)

    def service(self, s: Settings | None = None) -> ModelHubService:
        return ModelHubService(
            s or settings(),
            client=httpx.AsyncClient(transport=httpx.MockTransport(self)),
        )

    def paths(self) -> list[str]:
        return [request.url.path for request in self.calls]


# ------------------------------- query mapping ------------------------------


async def test_search_maps_every_supported_filter() -> None:
    hub = Hub()
    await hub.service().discover(
        q="qwen 3",
        task="text-generation",
        author="Qwen",
        provider="together",
        library="transformers",
        licence="apache-2.0",
        sort="likes",
        limit=20,
    )
    request = next(call for call in hub.calls if call.url.path == "/api/models")
    params = request.url.params
    assert params["search"] == "qwen 3"
    assert params["pipeline_tag"] == "text-generation"
    assert params["author"] == "Qwen"
    assert params["inference_provider"] == "together"
    assert params["library"] == "transformers"
    assert params["filter"] == "license:apache-2.0"
    assert params["sort"] == "likes"
    assert params["direction"] == "-1"
    assert params["limit"] == "20"
    assert "cardData" in params.get_list("expand")


async def test_parameter_size_filter_uses_hub_bounds() -> None:
    hub = Hub()
    await hub.service().discover(
        min_parameters=1_000_000_000, max_parameters=4_000_000_000
    )
    request = next(call for call in hub.calls if call.url.path == "/api/models")
    assert request.url.params["num_parameters"] == "min:1B,max:4B"


async def test_invalid_parameter_range_is_rejected() -> None:
    hub = Hub()
    with pytest.raises(AppError) as error:
        await hub.service().discover(
            min_parameters=10_000_000_000, max_parameters=1_000_000_000
        )
    assert error.value.code == "invalid_parameters"
    assert hub.calls == []


@pytest.mark.parametrize(
    "sort,expected",
    [
        ("downloads", "downloads"),
        ("likes", "likes"),
        ("trending", "trendingScore"),
        ("last_modified", "lastModified"),
        ("created", "createdAt"),
    ],
)
async def test_sort_values_use_hub_names(sort: str, expected: str) -> None:
    hub = Hub()
    await hub.service().discover(sort=sort)
    request = next(call for call in hub.calls if call.url.path == "/api/models")
    assert request.url.params["sort"] == expected


async def test_page_size_is_bounded() -> None:
    hub = Hub()
    result = await hub.service().discover(limit=500)
    assert result["page_size"] == 1
    request = next(call for call in hub.calls if call.url.path == "/api/models")
    assert request.url.params["limit"] == "50"


@pytest.mark.parametrize("value", ["../etc", "a/b/c", "org/model?x=1", "org\\model", ""])
async def test_invalid_model_ids_are_rejected(value: str) -> None:
    hub = Hub()
    with pytest.raises(AppError) as error:
        await hub.service().model_detail(value)
    assert error.value.code == "invalid_model_id"
    assert hub.calls == []


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("task", "made-up-task", "invalid_task"),
        ("provider", "bad provider", "invalid_provider"),
        ("library", "not-a-library", "invalid_library"),
        ("sort", "random", "invalid_sort"),
        ("cursor", "bad cursor!", "invalid_cursor"),
        ("q", "x" * 101, "invalid_search"),
    ],
)
async def test_invalid_filters_are_rejected(field: str, value: str, code: str) -> None:
    hub = Hub()
    with pytest.raises(AppError) as error:
        await hub.service().discover(**{field: value})
    assert error.value.code == code
    assert hub.calls == []


# ------------------------------- pagination ---------------------------------


async def test_pagination_uses_link_cursor() -> None:
    hub = Hub()
    hub.link = (
        '<https://huggingface.co/api/models?limit=1&cursor=eyJkb3dubG9hZHMiOjF9>; rel="next"'
    )
    first = await hub.service().discover(limit=1)
    assert first["next_cursor"] == "eyJkb3dubG9hZHMiOjF9"
    assert first["total"] is None

    hub.link = None
    second = await hub.service().discover(limit=1, cursor=first["next_cursor"])
    assert second["next_cursor"] is None
    page_request = [call for call in hub.calls if call.url.path == "/api/models"][-1]
    assert page_request.url.params["cursor"] == "eyJkb3dubG9hZHMiOjF9"


def test_cursor_extraction_rejects_other_hosts() -> None:
    assert extract_cursor('<https://evil.example/api?cursor=abc>; rel="next"') is None
    assert extract_cursor('<https://huggingface.co/api?cursor=abc>; rel="next"') == "abc"
    assert extract_cursor(None) is None


# -------------------------------- metadata ----------------------------------


async def test_search_result_metadata_and_values() -> None:
    result = await (Hub()).service().discover()
    item = result["items"][0]
    assert item["id"] == HUB_MODEL
    assert item["author"] == "org"
    assert item["downloads"] == 1200
    assert item["likes"] == 34
    assert item["licence"] == "apache-2.0"
    assert item["parameters"] == 500_000_000
    assert item["provider_count"] == 1
    assert item["hosted_available"] is True
    assert item["repository_url"] == "https://huggingface.co/org/Test-Model"


async def test_detail_contains_files_config_and_safe_summary() -> None:
    detail = await (Hub()).service().model_detail(HUB_MODEL)
    model = detail["model"]
    assert model["config"]["architectures"] == ["LlamaForCausalLM"]
    assert model["files"] == ["config.json", "onnx/model.onnx"]
    assert model["description"]
    assert "apache-2.0" not in model["description"]
    assert "<script>" not in model["description"]
    assert "alert" not in model["description"]


async def test_missing_metadata_is_unknown_not_a_crash() -> None:
    hub = Hub()
    hub.list_payload = [{"id": HUB_MODEL, "author": "org"}]
    hub.router = {"data": []}
    item = (await hub.service().discover())["items"][0]
    assert item["task"] is None
    assert item["licence"] is None
    assert item["compatibility"] == "UNKNOWN"
    assert item["hosted_ready"] is False
    assert item["local_candidate"] is False


async def test_gated_model_is_gated() -> None:
    hub = Hub()
    hub.list_payload = [model_payload(gated="manual")]
    item = (await hub.service().discover())["items"][0]
    assert item["gated"] is True
    assert item["compatibility"] == "GATED"
    assert item["hosted_ready"] is False


async def test_unknown_licence_blocks_hosted_ready() -> None:
    hub = Hub()
    hub.list_payload = [model_payload(cardData={"license": "unknown"}, tags=[])]
    item = (await hub.service().discover())["items"][0]
    assert item["licence"] == "unknown"
    assert item["licence_supported"] is False
    assert item["hosted_ready"] is False
    assert item["compatibility"] == "DISCOVERABLE"


async def test_hosted_mapping_is_validated_metadata_only() -> None:
    hub = Hub()
    item = (await hub.service().discover())["items"][0]
    assert item["compatibility"] == "HOSTED READY"
    provider = item["providers"][0]
    assert provider["name"] == "together"
    assert provider["context_length"] == 8192
    assert provider["pricing"] == {"input": 0.1, "output": 0.2}
    assert provider["supported_parameters"] == ["temperature", "top_p"]
    # No inference field is invented.
    assert "inference_verified" not in item


async def test_hub_mapping_is_a_fallback_when_router_is_down() -> None:
    hub = Hub()
    hub.router = {"data": []}
    hub.list_payload = [
        model_payload(
            inferenceProviderMapping={
                "fireworks-ai": {
                    "status": "live",
                    "providerId": "accounts/fireworks/models/test",
                    "task": "text-generation",
                }
            }
        )
    ]
    item = (await hub.service().discover())["items"][0]
    assert item["hosted_available"] is True
    assert item["providers"][0]["name"] == "fireworks-ai"
    assert item["providers"][0]["provider_model_id"] == "accounts/fireworks/models/test"


async def test_local_candidate_needs_size_library_and_task() -> None:
    hub = Hub()
    hub.list_payload = [
        model_payload(pipeline_tag="text-generation", library_name="transformers", safetensors={"total": 500_000_000})
    ]
    hub.router = {"data": []}
    local = (await hub.service().discover())["items"][0]
    assert local["compatibility"] == "LOCAL CANDIDATE"
    assert local["local_candidate"] is True

    hub2 = Hub()
    hub2.list_payload = [
        model_payload(library_name="gguf", safetensors={"total": 500_000_000})
    ]
    hub2.router = {"data": []}
    assert (await hub2.service().discover())["items"][0]["local_candidate"] is False

    hub3 = Hub()
    hub3.list_payload = [
        model_payload(safetensors={"total": 9_000_000_000})
    ]
    hub3.router = {"data": []}
    assert (await hub3.service().discover())["items"][0]["local_candidate"] is False


async def test_audio_tasks_stay_discoverable_and_never_executable() -> None:
    hub = Hub()
    hub.list_payload = [
        model_payload(pipeline_tag="automatic-speech-recognition", library_name="transformers")
    ]
    hub.router = {"data": []}
    item = (await hub.service().discover())["items"][0]
    # No local audio runtime and no allowlist entry: discovery only.
    assert item["compatibility"] == "LOCAL CANDIDATE"
    assert item["audio_task"] is True
    assert item["executable_audio"] is False
    assert item["hosted_ready"] is False
    assert item["audio_hosted_ready"] is False


# --------------------------------- caching ----------------------------------


async def test_search_and_detail_are_cached() -> None:
    hub = Hub()
    service = hub.service()
    first = await service.discover()
    second = await service.discover()
    assert first["cached"] is False
    assert second["cached"] is True
    list_calls = [p for p in hub.paths() if p == "/api/models"]
    assert len(list_calls) == 1

    one = await service.model_detail(HUB_MODEL)
    two = await service.model_detail(HUB_MODEL)
    assert one["cached"] is False
    assert two["cached"] is True
    assert hub.paths().count(f"/api/models/{HUB_MODEL}") == 1
    readme_calls = [p for p in hub.paths() if p.endswith("README.md")]
    assert len(readme_calls) == 1


async def test_cache_expires(monkeypatch) -> None:
    hub = Hub()
    s = settings(hub_cache_ttl_seconds=30)
    service = hub.service()  # shared HTTP only; TTL comes from service settings below
    service.settings = s
    await service.discover()
    monkeypatch.setattr("app.services.model_hub.time.monotonic", lambda: 10**9)
    await service.discover()
    assert len([p for p in hub.paths() if p == "/api/models"]) == 2


# -------------------------------- failures ----------------------------------


async def test_timeout_is_mapped_and_retried_once() -> None:
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectTimeout("slow")

    service = ModelHubService(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as error:
        await service.discover()
    assert error.value.code == "hub_timeout"
    assert calls == 2


async def test_upstream_outage_is_mapped_and_retried_once() -> None:
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="unavailable")

    service = ModelHubService(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as error:
        await service.discover()
    assert error.value.code == "hub_unavailable"
    assert calls == 2


async def test_rate_limit_is_mapped_without_retry() -> None:
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, text="slow down")

    service = ModelHubService(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as error:
        await service.discover()
    assert error.value.code == "hub_rate_limited"
    assert calls == 1


async def test_missing_detail_is_a_clear_404() -> None:
    hub = Hub()
    hub.detail_status = 404
    with pytest.raises(AppError) as error:
        await hub.service().model_detail(HUB_MODEL)
    assert error.value.code == "hub_model_not_found"
    assert error.value.status_code == 404


async def test_readme_failure_does_not_fail_detail() -> None:
    class NoReadme(Hub):
        async def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("README.md"):
                return httpx.Response(404)
            return await super().__call__(request)

    hub = NoReadme()
    detail = await hub.service().model_detail(HUB_MODEL)
    assert detail["model"]["description"] is None


# -------------------------------- security ----------------------------------


async def test_token_is_sent_but_never_returned_or_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    token = "hf_model_hub_secret"
    hub = Hub()
    service = hub.service(settings(hf_token=token))
    result = await service.discover()
    detail = await service.model_detail(HUB_MODEL)
    assert token not in json.dumps(result)
    assert token not in json.dumps(detail)
    assert token not in caplog.text
    assert all(
        call.headers.get("authorization") == f"Bearer {token}" for call in hub.calls
    )


async def test_no_chat_or_inference_endpoint_is_called() -> None:
    hub = Hub()
    service = hub.service()
    await service.discover()
    await service.model_detail(HUB_MODEL)
    assert all("chat/completions" not in path for path in hub.paths())
    assert all("weights" not in path for path in hub.paths())


# ---------------------------- API integration -------------------------------


async def test_discovery_rate_limit(client, settings, monkeypatch) -> None:
    from app.main import app

    hub = Hub()
    app.state.hub = hub.service()
    settings.hub_rate_limit_per_minute = 1
    limiter.clear()
    first = await client.get("/api/v1/models/discover?limit=5")
    assert first.status_code == 200
    assert first.json()["items"][0]["id"] == HUB_MODEL
    second = await client.get("/api/v1/models/discover?limit=5")
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"


async def test_detail_activation_requires_operator_allowlist(client, settings, monkeypatch) -> None:
    from app.main import app

    hub = Hub()
    app.state.hub = hub.service()
    limiter.clear()
    response = await client.get(f"/api/v1/models/discover/{HUB_MODEL}")
    assert response.status_code == 200
    body = response.json()
    assert body["executable"] is False
    assert body["activation"]["mode"] == "allowlist_required"
    assert "HF_HOSTED_ALLOWED_MODELS" in body["activation"]["message"]


async def test_detail_activation_for_an_enabled_model(client, settings) -> None:
    from app.main import app

    settings.hf_token = "token"
    settings.hf_hosted_enabled = True
    settings.hf_hosted_allowed_models = HUB_MODEL
    router = ModelRouter(settings)
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=f"hf:{HUB_MODEL}",
                hf_model_id=HUB_MODEL,
                provider="together",
                provider_model_id="org/test",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    app.state.router = router
    hub = Hub()
    app.state.hub = hub.service(settings)
    limiter.clear()
    response = await client.get(f"/api/v1/models/discover/{HUB_MODEL}")
    assert response.status_code == 200
    assert response.json()["executable"] is True
    assert response.json()["activation"]["mode"] == "hosted"


async def test_discovery_does_not_change_the_executable_catalogue(client, settings) -> None:
    from app.main import app

    settings.gemini_api_key = "gemini-key"
    app.state.hub = Hub().service()
    limiter.clear()
    before = (await client.get("/api/v1/models")).json()
    await client.get("/api/v1/models/discover")
    after = (await client.get("/api/v1/models")).json()
    assert before == after
    assert all(not model["id"].startswith("hf:") for model in after["models"])


async def test_invalid_model_id_route_returns_400(client, settings) -> None:
    from app.main import app

    app.state.hub = Hub().service()
    limiter.clear()
    response = await client.get("/api/v1/models/discover/..%2Fetc%2Fpasswd")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_model_id"


async def test_concurrent_identical_searches_share_one_upstream_call() -> None:
    hub = Hub()
    started = asyncio.Event()
    release = asyncio.Event()
    original = hub.__call__

    async def slow(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/models":
            started.set()
            await release.wait()
        return await original(request)

    service = ModelHubService(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(slow))
    )
    first = asyncio.create_task(service.discover())
    await asyncio.wait_for(started.wait(), timeout=1.0)
    second = asyncio.create_task(service.discover())
    await asyncio.sleep(0.05)
    release.set()
    one, two = await asyncio.gather(first, second)
    assert len([p for p in hub.paths() if p == "/api/models"]) == 1
    assert one["items"] == two["items"]
