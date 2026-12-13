from __future__ import annotations

from httpx import AsyncClient

import app.auth.deps as deps


async def test_guest_mode_has_no_identity(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/chat/stream",
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200


async def test_conversations_require_auth(client: AsyncClient) -> None:
    response = await client.get("/api/v1/conversations")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth_required"


async def test_invalid_token_is_rejected(client: AsyncClient, settings, monkeypatch) -> None:
    settings.supabase_url = "https://example.supabase.co"
    settings.supabase_anon_key = "anon"

    async def invalid(_: str):
        return None

    async def must_not_call(_: str):
        raise AssertionError("token cache should be bypassed")

    deps.clear_auth_cache()
    monkeypatch.setattr(deps, "_verify_with_supabase", invalid)
    response = await client.get(
        "/api/v1/conversations", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"
    deps.clear_auth_cache()


async def test_malformed_header(client: AsyncClient, settings) -> None:
    settings.supabase_url = "https://example.supabase.co"
    settings.supabase_anon_key = "anon"
    response = await client.get("/api/v1/conversations", headers={"Authorization": "Token abc"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


async def test_persistence_missing_is_clear(client: AsyncClient, settings, monkeypatch) -> None:
    settings.supabase_url = "https://example.supabase.co"
    settings.supabase_anon_key = "anon"

    async def valid(token: str):
        return deps.AuthUser(id="11111111-1111-1111-1111-111111111111", email="a@example.com", access_token=token)

    deps.clear_auth_cache()
    monkeypatch.setattr(deps, "_verify_with_supabase", valid)
    response = await client.get("/api/v1/conversations", headers={"Authorization": "Bearer good"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "persistence_not_configured"
    deps.clear_auth_cache()
