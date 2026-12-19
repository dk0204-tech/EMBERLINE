from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("ALLOW_GUEST", "true")

from app.core.config import Settings, get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.audio.router import AudioRouter  # noqa: E402
from app.providers.images import ImageProvider  # noqa: E402
from app.providers.router import ModelRouter  # noqa: E402
from app.services.local_catalogue import LocalModelCatalogue  # noqa: E402
from app.services.model_hub import ModelHubService  # noqa: E402
from app.storage.supabase import SupabaseStorage  # noqa: E402

GET_SETTINGS_MODULES = [
    "app.api.routes.health",
    "app.api.routes.meta",
    "app.api.routes.chat",
    "app.api.routes.documents",
    "app.api.routes.audio",
    "app.core.rate_limit",
    "app.services.ocr",
    "app.services.account",
    "app.database.session",
    "app.auth.deps",
]


def patch_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Settings:
    get_settings.cache_clear()
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    for module in GET_SETTINGS_MODULES:
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    return settings


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.core.rate_limit import limiter

    limiter.clear()
    yield
    limiter.clear()


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = Settings(
        _env_file=None,
        gemini_api_key="test-gemini-key",
        groq_api_key="",
        database_url="",
        supabase_url="",
        supabase_anon_key="",
        allow_guest=True,
        guest_rate_limit_per_minute=1000,
        user_rate_limit_per_minute=1000,
        image_rate_limit_per_minute=1000,
    )
    return patch_settings(monkeypatch, s)


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    app.dependency_overrides.clear()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def sse_events() -> Callable[[str], list[tuple[str, dict]]]:
    import json

    def parse(body: str) -> list[tuple[str, dict]]:
        events: list[tuple[str, dict]] = []
        for block in body.split("\n\n"):
            if not block.strip():
                continue
            event = "message"
            data = "{}"
            for line in block.splitlines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data = line[5:].strip()
            events.append((event, json.loads(data)))
        return events

    return parse
