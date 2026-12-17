"""Provider-neutral web search adapter interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.services.web_search.types import (
    ExtractResponse,
    SearchResponse,
    WebSearchQuery,
)


class WebSearchProvider(ABC):
    """A replaceable search/extraction provider.

    Implementations must:
    - keep credentials server-side and never include them in errors or logs;
    - return the provider's own search results only (never a generated answer);
    - enforce explicit depth, result and timeout limits;
    - raise ``ProviderError`` with stable codes for failure mapping.
    """

    name: str = "provider"

    @property
    @abstractmethod
    def configured(self) -> bool:
        """True when the provider has a usable server-side key."""

    @abstractmethod
    async def search(self, query: WebSearchQuery) -> SearchResponse:
        """Run one web/news search. Never request a generated answer."""

    @abstractmethod
    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None,
        extract_depth: str,
        timeout_seconds: float,
    ) -> ExtractResponse:
        """Extract controlled page content for already-selected public URLs."""

    async def aclose(self) -> None:
        """Release network resources."""
        return None
