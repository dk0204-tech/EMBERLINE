"""Optional reranking.

Reranking is a separate capability from embeddings and from chat generation.
No reranking model is configured in this codebase yet, so the adapter reports
``reranked=False`` and returns the passages in their incoming order. The
service never invents scores and never claims reranking happened when it did
not. When a reranking model is wired later, the same interface applies.
"""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.schemas.documents import RerankPassage, RerankResponse

logger = logging.getLogger("emberline.reranking")

MAX_PASSAGES = 50
MAX_BATCH = 8


class RerankingService:
    """Honest placeholder: reports unavailable until a model is configured."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        # No reranking model setting exists. This stays False on purpose.
        return False

    async def rerank(self, query: str, passages: list[RerankPassage]) -> RerankResponse:
        """Return passages unchanged with ``reranked=False``."""
        if len(passages) > MAX_PASSAGES:
            passages = passages[:MAX_PASSAGES]
        return RerankResponse(results=list(passages), reranked=False)
