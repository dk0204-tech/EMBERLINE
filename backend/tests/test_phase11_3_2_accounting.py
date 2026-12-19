"""Phase 11.3.2 accounting tests: provider usage, idempotency, safe fallback."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.services.web_search.base import WebSearchProvider
from app.services.web_search.security import SafeFetcher
from app.services.web_search.service import WebResearchService
from app.services.web_search.tavily import TavilyProvider
from app.services.web_search.types import (
    ExtractItem,
    ExtractResponse,
    SearchResponse,
    SearchResultItem,
    WebSearchQuery,
)
from app.services.web_search.usage import WebSearchCache, WebSearchUsage


def web_settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        database_url="",
        tavily_api_key="tvly-test-secret-key-1234",
        web_search_enabled=True,
        guest_rate_limit_per_minute=1000,
        user_rate_limit_per_minute=1000,
    )
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize(
    ("payload", "expected_credits", "expected_source", "expected_reason"),
    [
        ({"results": [], "usage": {"credits": 7}}, 7, "provider", None),
        ({"results": []}, 1, "estimate", "provider_usage_missing"),
        ({"results": [], "usage": {}}, 1, "estimate", "provider_usage_missing"),
        ({"results": [], "usage": {"credits": "bad"}}, 1, "estimate", "provider_usage_malformed"),
        ({"results": [], "usage": {"credits": 1.5}}, 1, "estimate", "provider_usage_malformed"),
        ({"results": [], "usage": {"credits": True}}, 1, "estimate", "provider_usage_malformed"),
        ({"results": [], "usage": {"credits": -2}}, 1, "estimate", "provider_usage_malformed"),
        ({"results": [], "usage": {"credits": 0}}, 1, "estimate", "provider_usage_nonpositive"),
    ],
)
async def test_tavily_search_actual_usage_and_estimate_reasons(
    payload: dict, expected_credits: int, expected_source: str, expected_reason: str | None
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    provider = TavilyProvider(web_settings(), transport=httpx.MockTransport(handler))
    try:
        response = await provider.search(WebSearchQuery(query="q", max_results=3))
    finally:
        await provider.aclose()
    assert response.credits == expected_credits
    assert response.credits_source == expected_source
    assert response.estimate_reason == expected_reason


async def test_tavily_extract_actual_usage_and_estimate_reason() -> None:
    payloads = [
        {"results": [], "usage": {"credits": 4}},
        {"results": []},
    ]
    calls = {"n": 0}

    def handler2(request: httpx.Request) -> httpx.Response:
        data = payloads[calls["n"]]
        calls["n"] += 1
        return httpx.Response(200, json=data)

    provider = TavilyProvider(web_settings(), transport=httpx.MockTransport(handler2))
    try:
        actual = await provider.extract(
            ["https://example.com/a"], query="q", extract_depth="basic", timeout_seconds=5
        )
        estimated = await provider.extract(
            ["https://example.com/a"], query="q", extract_depth="basic", timeout_seconds=5
        )
    finally:
        await provider.aclose()
    assert actual.credits == 4
    assert actual.credits_source == "provider"
    assert actual.estimate_reason is None
    assert estimated.credits == 1
    assert estimated.credits_source == "estimate"
    assert estimated.estimate_reason == "provider_usage_missing"


def test_process_local_duplicate_request_and_idempotent_settle_rollback() -> None:
    usage = WebSearchUsage(monthly_credit_limit=20)
    key = usage.record_reservation(
        4, provider="tavily", query="same", request_id="req-1"
    )
    again = usage.record_reservation(
        4, provider="tavily", query="same", request_id="req-1"
    )
    assert key == again
    assert usage.credits_used() == 4

    usage.settle_reservation(key, 3, reason="provider_usage_missing")
    usage.settle_reservation(key, 3)
    assert usage.credits_used() == 3
    assert usage.reservations[key].actual_credits == 3
    assert usage.reservations[key].estimate_reason == "provider_usage_missing"

    # Rollback after settlement is a no-op.
    usage.rollback_reservation(key)
    assert usage.credits_used() == 3

    key2 = usage.record_reservation(5, provider="tavily", query="other", request_id="req-2")
    usage.rollback_reservation(key2)
    usage.rollback_reservation(key2)
    assert usage.credits_used() == 3

    # Unknown reservation keeps credits held until explicit reconciliation.
    key3 = usage.record_reservation(2, provider="tavily", query="crash", request_id="req-3")
    usage.mark_unknown_reservation(key3)
    usage.rollback_reservation(key3)
    assert usage.credits_used() == 5  # 3 settled + 2 held
    usage.reconcile_unknown_reservation(key3)
    assert usage.credits_used() == 5
    assert usage.reservations[key3].status == "settled"


class _Provider(WebSearchProvider):
    name = "tavily"
    configured = True

    def __init__(
        self,
        *,
        search_credits: int = 1,
        search_source: str = "provider",
        search_reason: str | None = None,
        fail_search: bool = False,
        fail_extract: bool = False,
    ) -> None:
        self.search_credits = search_credits
        self.search_source = search_source
        self.search_reason = search_reason
        self.fail_search = fail_search
        self.fail_extract = fail_extract
        self.searches = 0
        self.extractions = 0

    async def search(self, query: WebSearchQuery) -> SearchResponse:
        self.searches += 1
        if self.fail_search:
            from app.core.errors import ProviderError

            raise ProviderError("web_search_unavailable", "unavailable", 503)
        return SearchResponse(
            query=query.query,
            results=(
                SearchResultItem(
                    title="Source",
                    url="https://example.com/a",
                    domain="example.com",
                    snippet="Snippet evidence.",
                    score=0.9,
                ),
            ),
            credits=self.search_credits,
            credits_source=self.search_source,  # type: ignore[arg-type]
            estimate_reason=self.search_reason,
        )

    async def extract(self, urls, *, query, extract_depth, timeout_seconds) -> ExtractResponse:
        self.extractions += 1
        if self.fail_extract:
            from app.core.errors import ProviderError

            raise ProviderError("web_search_timeout", "timeout", 504)
        return ExtractResponse(
            items=tuple(
                ExtractItem(url=url, content="Page evidence for the source.")
                for url in urls
            ),
            credits=1,
        )


async def test_service_records_actual_provider_credits_and_estimate_reason(monkeypatch) -> None:
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.services.web_search.service.validate_public_url", fake_validate)
    settings = web_settings()

    actual_provider = _Provider(search_credits=3, search_source="provider")
    actual_usage = WebSearchUsage(monthly_credit_limit=100)
    result = await WebResearchService(
        settings, provider=actual_provider, usage=actual_usage, cache=WebSearchCache()
    ).research(query="latest release")
    assert result.status == "ok"
    assert actual_usage.credits_used() == 4  # 3 search + 1 extract
    settled_keys = [
        key
        for key, record in actual_usage.reservations.items()
        if record.status == "settled"
    ]
    assert len(settled_keys) == 2
    assert all(record.estimate_reason is None for record in actual_usage.reservations.values())

    estimated_provider = _Provider(
        search_credits=1,
        search_source="estimate",
        search_reason="provider_usage_missing",
    )
    estimated_usage = WebSearchUsage(monthly_credit_limit=100)
    result2 = await WebResearchService(
        settings, provider=estimated_provider, usage=estimated_usage, cache=WebSearchCache()
    ).research(query="latest release")
    assert result2.status == "ok"
    assert any(
        record.estimate_reason == "provider_usage_missing"
        for record in estimated_usage.reservations.values()
    )


async def test_service_rolls_back_reservation_on_provider_failure(monkeypatch) -> None:
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.services.web_search.service.validate_public_url", fake_validate)
    settings = web_settings()
    usage = WebSearchUsage(monthly_credit_limit=100)
    provider = _Provider(fail_extract=True)
    result = await WebResearchService(
        settings, provider=provider, usage=usage, cache=WebSearchCache()
    ).research(query="latest release")
    assert result.status == "ok"  # snippet fallback remains safe
    assert provider.extractions == 1
    statuses = sorted(record.status for record in usage.reservations.values())
    assert statuses == ["failed", "settled"]
    assert usage.credits_used() == 1  # search settled; failed extraction rolled back


def test_safe_fetcher_disabled_by_default_and_no_network() -> None:
    assert SafeFetcher().allow_direct_fetch is False


def test_service_quota_block_still_raises_clear_error() -> None:
    usage = WebSearchUsage(monthly_credit_limit=0)
    with pytest.raises(AppError) as error:
        usage.record_reservation(1, query="q")
    assert error.value.code == "web_search_quota_exhausted"
