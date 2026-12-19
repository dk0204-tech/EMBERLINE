"""Tavily web search and extraction adapter (Phase 11.3).

Official endpoints (checked for Phase 11.3):
- ``POST https://api.tavily.com/search``
- ``POST https://api.tavily.com/extract``

Auth uses ``Authorization: Bearer <TAVILY_API_KEY>``. The key is read only
from server settings and is never included in logs, errors, metadata or
responses. ``include_answer`` is always ``false``: Emberline never uses
Tavily's generated answer as the final answer. Free-tier protections live in
``service.py`` (explicit depth, bounded requests, usage ceiling, cache, no
paid fallback).
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.services.confidentiality import sanitize_untrusted_text
from app.services.web_search.base import WebSearchProvider
from app.services.web_search.security import UnsafeUrlError, validate_url_syntax
from app.services.web_search.types import (
    ExtractItem,
    ExtractResponse,
    SearchResponse,
    SearchResultItem,
    WebSearchQuery,
)

logger = logging.getLogger("emberline.web_search.tavily")

TAVILY_PROVIDER_NAME = "tavily"
DEFAULT_MAX_EXTRACT_CHARS = 12_000


def _iso_now(clock: time.Callable[[], float] | Any) -> str:
    return datetime.fromtimestamp(clock(), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_date(value: object) -> str | None:
    """Preserve a provider publication date without inventing or shifting it.

    Tavily may return a best-estimate publish or last-updated date. We keep the
    date as a calendar date when parseable and otherwise the raw short string.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    # Try ISO date/datetime prefixes (e.g. 2026-12-17T08:00:00Z).
    candidate = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
        return parsed.date().isoformat()
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text[:10])
        return parsed.date().isoformat()
    except ValueError:
        pass
    return sanitize_untrusted_text(text, max_chars=40) or None


def _domain_for(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    return host


class TavilyProvider(WebSearchProvider):
    name = TAVILY_PROVIDER_NAME

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: time.Callable[[], float] | Any = time.time,
    ) -> None:
        self.settings = settings
        self._clock = clock
        self._client = httpx.AsyncClient(
            base_url=str(settings.web_search_base_url).rstrip("/"),
            timeout=httpx.Timeout(float(settings.web_search_timeout_seconds)),
            transport=transport,
        )

    @property
    def configured(self) -> bool:
        return bool(str(self.settings.tavily_api_key or "").strip())

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        key = str(self.settings.tavily_api_key or "").strip()
        if not key:
            raise ProviderError(
                "web_search_not_configured",
                "Web search is not configured on the server.",
                503,
            )
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        headers = self._headers()
        try:
            response = await self._client.post(path, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            logger.warning("tavily_timeout path=%s", path)
            raise ProviderError(
                "web_search_timeout", "Web search did not answer in time.", 504
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("tavily_transport_error path=%s error=%s", path, type(exc).__name__)
            raise ProviderError(
                "web_search_unavailable", "The web search provider is unreachable.", 503
            ) from exc
        status = response.status_code
        if status >= 400:
            # Never log or return the provider body: it can echo request data.
            logger.warning("tavily_http_error path=%s status=%s", path, status)
            raise self._status_error(status)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(
                "web_search_invalid_response",
                "The web search provider returned an invalid response.",
                502,
            ) from exc
        if not isinstance(data, dict):
            raise ProviderError(
                "web_search_invalid_response",
                "The web search provider returned an invalid response.",
                502,
            )
        return data

    @staticmethod
    def _status_error(status: int) -> ProviderError:
        if status in (401, 403):
            return ProviderError(
                "web_search_auth_failed",
                "The web search API key was rejected by the provider.",
                502,
            )
        if status == 429:
            return ProviderError(
                "web_search_rate_limited",
                "The web search rate limit is reached. Please wait and try again.",
                429,
            )
        if status in (432, 433, 434):
            return ProviderError(
                "web_search_quota_exhausted",
                "The web search quota is exhausted. Web search is temporarily unavailable.",
                429,
            )
        if status >= 500:
            return ProviderError(
                "web_search_unavailable",
                "The web search provider is temporarily unavailable.",
                503,
            )
        return ProviderError(
            "web_search_invalid_response",
            "The web search request was rejected by the provider.",
            502,
        )

    async def search(self, query: WebSearchQuery) -> SearchResponse:
        payload: dict[str, Any] = {
            "query": query.query,
            "search_depth": query.depth,
            "topic": query.topic,
            "max_results": max(1, min(int(query.max_results), 20)),
            # Never use a provider-generated answer as Emberline's answer.
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "include_published_date": True,
            "include_usage": True,
        }
        if query.freshness == "custom":
            if query.start_date:
                payload["start_date"] = query.start_date
            if query.end_date:
                payload["end_date"] = query.end_date
            payload["filter_by_published_date"] = True
        elif query.freshness in {"day", "week", "month", "year"}:
            payload["time_range"] = query.freshness
            payload["filter_by_published_date"] = True

        data = await self._post("/search", payload)
        raw_results = data.get("results", [])
        if not isinstance(raw_results, list):
            raise ProviderError(
                "web_search_invalid_response",
                "The web search provider returned an invalid response.",
                502,
            )
        results: list[SearchResultItem] = []
        retrieved_at = _iso_now(self._clock)
        for item in raw_results:
            if len(results) >= query.max_results:
                break
            if not isinstance(item, dict):
                continue
            url_value = item.get("url")
            if not isinstance(url_value, str):
                continue
            try:
                url = validate_url_syntax(url_value)
            except UnsafeUrlError:
                # Non-http(s), credential-bearing or private URLs never enter
                # the research pipeline.
                continue
            title = sanitize_untrusted_text(str(item.get("title") or ""), max_chars=200)
            if not title:
                title = _domain_for(url) or "Untitled source"
            snippet = sanitize_untrusted_text(str(item.get("content") or ""), max_chars=600)
            score_value = item.get("score")
            try:
                score = float(score_value) if score_value is not None else None
            except (TypeError, ValueError):
                score = None
            results.append(
                SearchResultItem(
                    title=title,
                    url=url,
                    domain=_domain_for(url),
                    snippet=snippet,
                    score=score,
                    published_date=normalize_date(item.get("published_date")),
                    retrieved_at=retrieved_at,
                )
            )
        fallback_credits = 2 if query.depth == "advanced" else 1
        credits, credits_source, estimate_reason = _provider_credits(
            data, fallback=fallback_credits
        )
        request_id = data.get("request_id")
        return SearchResponse(
            query=query.query,
            results=tuple(results),
            credits=max(0, credits),
            request_id=str(request_id) if request_id else None,
            credits_source=credits_source,  # type: ignore[arg-type]
            estimate_reason=estimate_reason,
        )

    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None,
        extract_depth: str,
        timeout_seconds: float,
    ) -> ExtractResponse:
        if not urls:
            return ExtractResponse(items=(), credits=0)
        bounded_urls = urls[:20]
        payload: dict[str, Any] = {
            "urls": bounded_urls,
            "extract_depth": "advanced" if extract_depth == "advanced" else "basic",
            "include_images": False,
            "include_favicon": False,
            "include_published_date": True,
            "format": "markdown",
            "timeout": int(max(1, min(60, round(float(timeout_seconds))))),
            "include_usage": True,
        }
        if query:
            payload["query"] = query
            payload["chunks_per_source"] = 3 if extract_depth == "advanced" else 2

        data = await self._post("/extract", payload)
        raw_results = data.get("results", [])
        if not isinstance(raw_results, list):
            raise ProviderError(
                "web_search_invalid_response",
                "The web search provider returned an invalid response.",
                502,
            )
        items: list[ExtractItem] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url_value = item.get("url")
            if not isinstance(url_value, str):
                continue
            try:
                url = validate_url_syntax(url_value)
            except UnsafeUrlError:
                continue
            raw_content = item.get("raw_content")
            content = (
                sanitize_untrusted_text(str(raw_content), max_chars=DEFAULT_MAX_EXTRACT_CHARS)
                if isinstance(raw_content, str)
                else ""
            )
            title_value = item.get("title")
            title = (
                sanitize_untrusted_text(str(title_value), max_chars=200)
                if tool_safe_str(title_value)
                else None
            )
            items.append(
                ExtractItem(
                    url=url,
                    content=content,
                    title=title or None,
                    published_date=normalize_date(item.get("published_date")),
                )
            )
        failed = data.get("failed_results", [])
        if isinstance(failed, list):
            for entry in failed:
                if not isinstance(entry, dict):
                    continue
                url_value = entry.get("url")
                if not isinstance(url_value, str):
                    continue
                items.append(
                    ExtractItem(
                        url=url_value[:MAX_URL_LENGTH],
                        content="",
                        error="The source page could not be extracted.",
                    )
                )
        per_five = 2 if extract_depth == "advanced" else 1
        fallback_credits = max(0, math.ceil(len(bounded_urls) / 5)) * per_five
        credits, credits_source, estimate_reason = _provider_credits(
            data, fallback=fallback_credits
        )
        request_id = data.get("request_id")
        return ExtractResponse(
            items=tuple(items),
            credits=max(0, credits),
            request_id=str(request_id) if request_id else None,
            credits_source=credits_source,  # type: ignore[arg-type]
            estimate_reason=estimate_reason,
        )


def _provider_credits(
    data: dict[str, Any], *, fallback: int
) -> tuple[int, str, str | None]:
    """Return (credits, source, reason) without silently hiding a fallback.

    Policy: use the provider's reported credits when present and valid. If the
    usage block is missing, malformed or non-positive, use the documented
    conservative estimate and record the reason so accounting can store it.
    """
    usage = data.get("usage")
    if not isinstance(usage, dict) or "credits" not in usage or usage.get("credits") is None:
        return max(0, int(fallback)), "estimate", "provider_usage_missing"
    raw = usage.get("credits")
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return max(0, int(fallback)), "estimate", "provider_usage_malformed"
    try:
        if isinstance(raw, float):
            if not raw.is_integer():
                raise ValueError("non-integer credits")
            value = int(raw)
        elif isinstance(raw, str):
            text = raw.strip()
            if not text or not text.lstrip("-").isdigit():
                raise ValueError("non-numeric credits")
            value = int(text)
        else:
            value = int(raw)
    except (TypeError, ValueError):
        return max(0, int(fallback)), "estimate", "provider_usage_malformed"
    if value < 0:
        return max(0, int(fallback)), "estimate", "provider_usage_malformed"
    if value == 0:
        return max(0, int(fallback)), "estimate", "provider_usage_nonpositive"
    return value, "provider", None


def tool_safe_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


MAX_URL_LENGTH = 2048


def build_web_provider(settings: Settings) -> WebSearchProvider:
    """Create the configured provider. Tavily is the first provider."""
    return TavilyProvider(settings)
