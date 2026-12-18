"""Provider-neutral web search contracts (Phase 11.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SearchDepth = Literal["quick", "standard", "deep"]
Freshness = Literal["any", "day", "week", "month", "year", "custom"]
SearchTopic = Literal["general", "news"]
TavilyDepth = Literal["basic", "advanced"]


@dataclass(frozen=True)
class WebSearchQuery:
    query: str
    max_results: int
    depth: TavilyDepth = "basic"
    topic: SearchTopic = "general"
    freshness: Freshness = "any"
    start_date: str | None = None
    end_date: str | None = None


@dataclass(frozen=True)
class SearchResultItem:
    title: str
    url: str
    domain: str
    snippet: str
    score: float | None = None
    published_date: str | None = None
    retrieved_at: str | None = None


@dataclass(frozen=True)
class SearchResponse:
    query: str
    results: tuple[SearchResultItem, ...] = ()
    credits: int = 0
    request_id: str | None = None
    cached: bool = False
    credits_source: Literal["provider", "estimate"] = "provider"
    estimate_reason: str | None = None


@dataclass(frozen=True)
class ExtractItem:
    url: str
    content: str = ""
    title: str | None = None
    published_date: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ExtractResponse:
    items: tuple[ExtractItem, ...] = ()
    credits: int = 0
    request_id: str | None = None
    credits_source: Literal["provider", "estimate"] = "provider"
    estimate_reason: str | None = None


@dataclass
class WebSource:
    """Public source card metadata plus private evidence excerpt."""

    id: str
    title: str
    url: str
    domain: str
    published_date: str | None
    retrieved_at: str
    description: str
    relevance: float | None = None
    used: bool = True
    excluded_reason: str | None = None
    content: str = ""  # full/sanitized excerpt passed to the model only
    content_kind: str = "extracted"  # "extracted" | "search_snippet"
    truncated: bool = False

    def public_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "published_date": self.published_date,
            "retrieved_at": self.retrieved_at,
            "description": self.description,
            "relevance": self.relevance,
            "used": self.used,
            "excluded_reason": self.excluded_reason,
            "content_kind": self.content_kind,
            "truncated": self.truncated,
        }


@dataclass
class WebResearchResult:
    status: str = "ok"
    mode: str = "manual"
    depth: SearchDepth = "standard"
    freshness: Freshness = "any"
    news: bool = False
    provider: str = "tavily"
    queries: list[str] = field(default_factory=list)
    sources: list[WebSource] = field(default_factory=list)
    context_text: str = ""
    context_tokens: int = 0
    context_chars: int = 0
    excluded_sources: list[dict[str, object]] = field(default_factory=list)
    usage: dict[str, object] = field(default_factory=dict)
    error_code: str | None = None
    message: str | None = None
    cancelled: bool = False

    @property
    def used_sources(self) -> list[WebSource]:
        return [source for source in self.sources if source.used]

    def summary(self) -> dict[str, object]:
        return {
            "status": self.status,
            "mode": self.mode,
            "depth": self.depth,
            "freshness": self.freshness,
            "news": self.news,
            "provider": self.provider,
            "queries": list(self.queries),
            "sources_used": len(self.used_sources),
            "sources_total": len(self.sources),
            "excluded_sources": list(self.excluded_sources),
            "context_tokens": self.context_tokens,
            "context_chars": self.context_chars,
            "usage": dict(self.usage),
            "error_code": self.error_code,
            "message": self.message,
            "cancelled": self.cancelled,
        }


class WebSearchCancelled(Exception):
    """Raised when the user cancels an in-flight research request."""
