from httpx import AsyncClient


async def test_live(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_reports_degraded_without_keys(client: AsyncClient, settings) -> None:
    settings.gemini_api_key = ""
    response = await client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["inference"] == "not_configured"
    assert set(body["checks"]) >= {"database", "ocr", "inference", "image_generation"}


async def test_public_config_has_no_secrets(client: AsyncClient) -> None:
    response = await client.get("/api/v1/config/public")
    assert response.status_code == 200
    text = response.text
    assert "test-gemini-key" not in text
    assert response.json()["guest_mode"] is True


async def test_models_returns_allowlist(client: AsyncClient) -> None:
    response = await client.get("/api/v1/models")
    assert response.status_code == 200
    body = response.json()
    ids = [m["id"] for m in body["models"]]
    assert "gemini-3.8-flash" in ids
    assert body["default"]
    assert "test-gemini-key" not in response.text
