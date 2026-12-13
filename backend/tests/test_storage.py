from __future__ import annotations

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.storage.supabase import SupabaseStorage

USER = "11111111-1111-1111-1111-111111111111"


def settings() -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co",
        supabase_anon_key="anon",
        supabase_service_role_key="service",
        supabase_storage_bucket="generated-images",
        database_url="",
    )


def storage(handler) -> SupabaseStorage:
    return SupabaseStorage(settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_upload_uses_service_role_and_owned_path() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == f"/storage/v1/object/generated-images/{USER}/img.jpg"
        assert request.headers["authorization"] == "Bearer service"
        assert request.headers["x-upsert"] == "false"
        assert request.content == b"jpeg"
        return httpx.Response(200, json={"Key": f"{USER}/img.jpg"})

    stored = await storage(handler).upload(USER, f"{USER}/img.jpg", b"jpeg", "image/jpeg")
    assert stored == f"{USER}/img.jpg"


async def test_path_traversal_and_foreign_paths_are_rejected() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request should be sent")

    with pytest.raises(AppError) as error:
        await storage(handler).upload(USER, "other-user/img.jpg", b"x", "image/jpeg")
    assert error.value.status_code == 403

    with pytest.raises(AppError):
        await storage(handler).upload(USER, f"{USER}/../other/img.jpg", b"x", "image/jpeg")


async def test_signed_url_is_returned() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/storage/v1/object/sign/generated-images/{USER}/img.jpg"
        return httpx.Response(
            200, json={"signedURL": f"/object/sign/generated-images/{USER}/img.jpg?token=abc"}
        )

    url = await storage(handler).signed_url(USER, f"{USER}/img.jpg")
    assert url is not None
    assert url.endswith("?token=abc")


async def test_missing_storage_configuration_raises() -> None:
    provider = SupabaseStorage(Settings(_env_file=None, supabase_url="", supabase_service_role_key=""))
    with pytest.raises(AppError) as error:
        await provider.upload(USER, f"{USER}/img.jpg", b"x", "image/jpeg")
    assert error.value.code == "storage_not_configured"
