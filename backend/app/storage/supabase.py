"""Private Supabase Storage client.

Uploads use the service role on the backend. Object paths always start with the
verified user id, and every method checks that prefix. The bucket is private;
browsers receive short-lived signed URLs only.
"""

from __future__ import annotations

import logging
import mimetypes

import httpx

from app.core.config import Settings
from app.core.errors import AppError

logger = logging.getLogger("emberline.storage")


class SupabaseStorage:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return self.settings.storage_configured

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0))
        return self._owned_client

    def _url(self, path: str) -> str:
        return f"{self.settings.supabase_url.rstrip('/')}/storage/v1/{path.lstrip('/')}"

    def _headers(self, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
            "apikey": self.settings.supabase_service_role_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    @staticmethod
    def owned_path(user_id: str, path: str) -> str:
        clean = path.replace("\\", "/").lstrip("/")
        if ".." in clean.split("/") or not clean.startswith(f"{user_id}/"):
            raise AppError("storage_forbidden", "The object path does not belong to this user.", 403)
        return clean

    async def upload(self, user_id: str, path: str, data: bytes, mime: str) -> str:
        if not self.configured:
            raise AppError(
                "storage_not_configured", "Private image storage is not configured on the server.", 503
            )
        clean = self.owned_path(user_id, path)
        client = await self._get_client()
        bucket = self.settings.supabase_storage_bucket
        response = await client.post(
            self._url(f"object/{bucket}/{clean}"),
            headers={**self._headers(mime or "application/octet-stream"), "x-upsert": "false"},
            content=data,
        )
        if response.status_code not in (200, 201):
            logger.warning("storage_upload_failed status=%s", response.status_code)
            raise AppError("storage_upload_failed", "The image could not be stored securely.", 502)
        return clean

    async def upload_if_absent(
        self, user_id: str, path: str, data: bytes, mime: str
    ) -> str:
        """Upload unless the object already exists, then verify the path."""
        clean = self.owned_path(user_id, path)
        if await self.download(user_id, clean) is not None:
            return clean
        return await self.upload(user_id, clean, data, mime)

    async def download(self, user_id: str, path: str) -> bytes | None:
        if not self.configured:
            return None
        clean = self.owned_path(user_id, path)
        bucket = self.settings.supabase_storage_bucket
        client = await self._get_client()
        response = await client.get(
            self._url(f"object/authenticated/{bucket}/{clean}"), headers=self._headers()
        )
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            logger.warning("storage_download_failed status=%s", response.status_code)
            raise AppError("storage_download_failed", "The stored image could not be read.", 502)
        return response.content

    async def signed_url(self, user_id: str, path: str, expires_in: int = 3_600) -> str | None:
        if not self.configured:
            return None
        clean = self.owned_path(user_id, path)
        bucket = self.settings.supabase_storage_bucket
        client = await self._get_client()
        response = await client.post(
            self._url(f"object/sign/{bucket}/{clean}"),
            headers=self._headers("application/json"),
            json={"expiresIn": expires_in},
        )
        if response.status_code != 200:
            logger.warning("storage_sign_failed status=%s", response.status_code)
            return None
        try:
            signed = response.json().get("signedURL")
        except ValueError:
            return None
        if not signed:
            return None
        if signed.startswith("http"):
            return signed
        return self._url(signed.lstrip("/"))

    async def delete(self, user_id: str, path: str) -> bool:
        if not self.configured:
            return False
        clean = self.owned_path(user_id, path)
        bucket = self.settings.supabase_storage_bucket
        client = await self._get_client()
        response = await client.request(
            "DELETE", self._url(f"object/{bucket}/{clean}"), headers=self._headers()
        )
        return response.status_code in (200, 204, 404)

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None


def guess_mime(path: str, fallback: str) -> str:
    return mimetypes.guess_type(path)[0] or fallback
