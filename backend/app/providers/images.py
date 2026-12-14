from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.core.image_validation import inspect_image

ASPECT_SIZES: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "16:9": (1024, 576),
    "9:16": (576, 1024),
    "4:3": (1024, 768),
    "3:4": (768, 1024),
}


@dataclass
class GeneratedImage:
    data: bytes
    mime: str
    width: int
    height: int
    model: str


class ImageProvider:
    name = "cloudflare"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.cloudflare_account_id and self.settings.cloudflare_api_token)

    @property
    def model_name(self) -> str:
        return self.settings.cloudflare_image_model

    async def _client_or_new(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0))
        return self._owned_client

    async def generate(self, prompt: str, aspect_ratio: str = "1:1") -> GeneratedImage:
        if not self.configured:
            raise ProviderError(
                "image_provider_unavailable",
                "Image generation is not configured. Add the Cloudflare account ID and token.",
                503,
            )
        if aspect_ratio not in ASPECT_SIZES:
            raise AppError("invalid_aspect_ratio", "Choose one of 1:1, 16:9, 9:16, 4:3 or 3:4.")
        width, height = ASPECT_SIZES[aspect_ratio]
        model = self.settings.cloudflare_image_model
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.settings.cloudflare_account_id}/ai/run/{model}"
        )
        client = await self._client_or_new()
        try:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {self.settings.cloudflare_api_token}"},
                files={
                    "prompt": (None, prompt),
                    "width": (None, str(width)),
                    "height": (None, str(height)),
                },
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("image_timeout", "The image provider timed out.", 504) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                "image_provider_error", "Could not reach the image provider.", 502
            ) from exc

        if response.status_code == 429:
            raise ProviderError(
                "image_quota_exhausted",
                "The Cloudflare Workers AI daily free allocation is used up. Try again tomorrow.",
                429,
            )
        if response.status_code in (401, 403):
            raise ProviderError(
                "image_auth_failed", "Cloudflare rejected the API token.", 502
            )
        if response.status_code != 200:
            raise ProviderError(
                "image_provider_error",
                f"The image provider returned {response.status_code}.",
                502,
            )
        try:
            payload = response.json()
            image_b64 = payload["result"]["image"]
            if not isinstance(image_b64, str):
                raise TypeError("Image response must be base64 text.")
            data = base64.b64decode(image_b64, validate=True)
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            raise ProviderError(
                "image_provider_error", "The image provider returned no valid image.", 502
            ) from exc
        mime, actual_width, actual_height = inspect_image(data, generated=True)
        return GeneratedImage(
            data=data, mime=mime, width=actual_width, height=actual_height, model=model
        )

    async def health_check(self) -> bool:
        return self.configured

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
