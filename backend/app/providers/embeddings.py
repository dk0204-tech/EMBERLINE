"""Embedding adapter for Hugging Face Inference Providers.

Embeddings use the dedicated ``POST /v1/embeddings`` endpoint. They never go
through the chat completion endpoint. The model must be explicitly configured
in the server settings; the service never silently picks one from discovery.

Expected upstream response (HF Router, OpenAI-compatible)::

    {
      "object": "list",
      "data": [{"object": "embedding", "index": 0, "embedding": [...]}, ...],
      "model": "...",
      "usage": {"prompt_tokens": ..., "total_tokens": ...}
    }

Validation:
- Every returned vector is checked: it must be a list of finite numbers.
- All vectors in one response must share one dimension.
- The dimension must match the configured dimension when one is set.
- The model id must be explicit. No auto-selection.
- Unknown dimensions stay unknown until the first successful call measures them.
"""

from __future__ import annotations

import logging
import math
import re

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ProviderError

logger = logging.getLogger("emberline.embeddings")

MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
MAX_BATCH = 32
MAX_INPUTS = 400


class EmbeddingService:
    """Generate embeddings through HF Inference Providers.

    The embedding model is read from ``settings.embedding_model_id``. When it
    is empty the service is unconfigured and every call fails closed with a
    clear message. The token stays on the server and is never returned.
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.embedding_model_id and self.settings.hf_token)

    @property
    def dimensions_configured(self) -> bool:
        return self.settings.embedding_dimensions is not None

    @property
    def model_id(self) -> str:
        return self.settings.embedding_model_id or ""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            timeout = httpx.Timeout(
                max(5.0, float(self.settings.hf_hosted_request_timeout)), connect=10.0
            )
            self._owned_client = httpx.AsyncClient(timeout=timeout)
        return self._owned_client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.hf_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _url(self) -> str:
        return f"{self.settings.hf_router_base_url.rstrip('/')}/embeddings"

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return one validated vector per input, in input order.

        Fails closed with ``embedding_dimensions_not_configured`` when
        ``EMBEDDING_DIMENSIONS`` is not set. The dimension is required
        before production indexing; an unknown dimension is never treated
        as 384.
        """
        if not self.configured:
            raise AppError(
                "embedding_not_configured",
                "No embedding model is configured on the server. Set EMBEDDING_MODEL_ID.",
                503,
            )
        model_id = self.settings.embedding_model_id
        if not MODEL_ID_PATTERN.match(model_id):
            raise AppError(
                "embedding_not_configured",
                "The configured embedding model id is not valid.",
                503,
            )
        expected = self.settings.embedding_dimensions
        if expected is None:
            raise AppError(
                "embedding_dimensions_not_configured",
                "EMBEDDING_DIMENSIONS is not set. Set the exact vector size for the configured model.",
                503,
            )
        if not texts:
            return []
        if len(texts) > MAX_INPUTS:
            raise AppError("embedding_too_many_inputs", "Too many texts in one request.", 400)
        clean = [text[:8000] for text in texts]
        vectors: list[list[float]] = []
        for start in range(0, len(clean), MAX_BATCH):
            batch = clean[start : start + MAX_BATCH]
            vectors.extend(await self._embed_batch(batch, model_id))
        # The configured dimension is required and must match exactly.
        # A different size is rejected so incompatible spaces never mix.
        dimensions = {len(vector) for vector in vectors}
        if len(dimensions) != 1:
            raise ProviderError(
                "embedding_dimension_mismatch",
                "The embedding service returned vectors of different sizes.",
                502,
            )
        if vectors and len(vectors[0]) != expected:
            raise ProviderError(
                "embedding_dimension_mismatch",
                "The embedding service returned a different vector size than configured.",
                502,
            )
        return vectors

    async def _embed_batch(self, batch: list[str], model_id: str) -> list[list[float]]:
        client = await self._get_client()
        try:
            response = await client.post(
                self._url(),
                json={"model": model_id, "input": batch},
                headers=self._headers(),
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "embedding_timeout", "The embedding service did not answer in time.", 504
            ) from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                "embedding_unavailable", "The embedding service is unreachable.", 503
            ) from exc
        if response.status_code != 200:
            self._raise_for_status(response.status_code)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "embedding_invalid_response",
                "The embedding service returned an invalid response.",
                502,
            ) from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) != len(batch):
            raise ProviderError(
                "embedding_invalid_response",
                "The embedding service returned the wrong number of vectors.",
                502,
            )
        ordered: dict[int, list[float]] = {}
        for item in data:
            if not isinstance(item, dict):
                raise ProviderError(
                    "embedding_invalid_response",
                    "The embedding service returned a malformed vector.",
                    502,
                )
            index = item.get("index")
            raw = item.get("embedding")
            if not isinstance(index, int) or isinstance(index, bool) or index not in range(len(batch)):
                raise ProviderError(
                    "embedding_invalid_response",
                    "The embedding service returned a malformed vector index.",
                    502,
                )
            ordered[index] = _validate_vector(raw)
        if set(ordered) != set(range(len(batch))):
            raise ProviderError(
                "embedding_invalid_response",
                "The embedding service returned incomplete vectors.",
                502,
            )
        return [ordered[index] for index in range(len(batch))]

    @staticmethod
    def _raise_for_status(status: int) -> None:
        # Logs carry the status only, never the upstream body or the token.
        logger.warning("embedding_upstream_status=%s", status)
        if status in (401, 403):
            raise ProviderError(
                "embedding_auth_failed",
                "The embedding service rejected the server credentials.",
                502,
            )
        if status == 404:
            raise ProviderError(
                "embedding_model_unavailable",
                "The configured embedding model is not available on this provider.",
                502,
            )
        if status == 429:
            raise ProviderError(
                "embedding_rate_limited",
                "The embedding service rate limit is reached. Try again later.",
                429,
            )
        if status in (400, 422):
            raise ProviderError(
                "embedding_invalid_request",
                "The embedding service rejected the request.",
                400,
            )
        if status in (502, 503, 504):
            raise ProviderError(
                "embedding_unavailable", "The embedding service is temporarily unavailable.", 503
            )
        raise ProviderError("embedding_error", f"The embedding request failed ({status}).", 502)

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None


def _validate_vector(raw: object) -> list[float]:
    """Return finite floats, or raise. Never fabricate a vector."""
    if not isinstance(raw, list) or not raw:
        raise ProviderError(
            "embedding_invalid_response",
            "The embedding service returned an empty vector.",
            502,
        )
    if len(raw) > 4096:
        raise ProviderError(
            "embedding_invalid_response",
            "The embedding service returned an oversized vector.",
            502,
        )
    vector: list[float] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ProviderError(
                "embedding_invalid_response",
                "The embedding service returned a non-numeric value.",
                502,
            )
        number = float(value)
        if not math.isfinite(number):
            raise ProviderError(
                "embedding_invalid_response",
                "The embedding service returned a non-finite value.",
                502,
            )
        vector.append(number)
    return vector


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Bounded Python cosine used by the JSON fallback path."""
    if len(left) != len(right) or not left:
        raise ValueError("Vectors must have the same non-zero length.")
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    return dot / (math.sqrt(left_norm) * math.sqrt(right_norm))
