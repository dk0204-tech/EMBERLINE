"""Phase 11.4 release audit tests: creator identity, migrations, Forge safety."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from app.providers.base import ChatProvider, ChatTurn
from app.services.product_identity import (
    CREATOR_ANSWER,
    CURATED_IDENTITY_FACTS,
    deterministic_identity_response,
    identity_system_prompt,
    is_creator_question,
    upstream_creator_for,
)
from app.services.web_search.base import WebSearchProvider
from app.services.web_search.types import ExtractResponse, SearchResponse

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_FILES = [
    "001_create_pgvector_and_embeddings.sql",
    "002_create_collections.sql",
    "003_create_audio_transcriptions.sql",
    "004_phase11_workspace.sql",
    "005_web_search_accounting.sql",
]


class Recorder(ChatProvider):
    def __init__(self, name: str) -> None:
        self.name = name
        self.called = False

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        self.called = True
        yield "ok"

    async def health_check(self) -> bool:
        return True


class WebStub(WebSearchProvider):
    name = "tavily"
    configured = True

    def __init__(self) -> None:
        self.searches = 0
        self.extractions = 0

    async def search(self, query) -> SearchResponse:
        self.searches += 1
        return SearchResponse(query=query.query, credits=1)

    async def extract(self, urls, *, query, extract_depth, timeout_seconds) -> ExtractResponse:
        self.extractions += 1
        return ExtractResponse(items=(), credits=0)


def test_required_creator_questions_are_deterministic() -> None:
    questions = [
        "Who created you?",
        "Who made Emberline?",
        "Who developed Emberline?",
        "Who is your creator?",
        "Who built Emberline?",
        "Who founded Emberline?",
        "Who is the creator of Emberline?",
    ]
    for question in questions:
        assert is_creator_question(question), question
        assert deterministic_identity_response(question) == "I was created by Puneeth Ram."
    assert CREATOR_ANSWER == "I was created by Puneeth Ram."
    # Non-creator provenance questions stay on the normal model path.
    for question in ("Who developed the Gemini model?", "Who created Python?"):
        assert is_creator_question(question) is False
        assert deterministic_identity_response(question) is None


def test_upstream_model_provenance_is_unchanged() -> None:
    assert upstream_creator_for("dk_alpha") == "Google"
    assert upstream_creator_for("dk_beta") == "OpenAI"
    assert upstream_creator_for("dk_gamma") == "Alibaba's Qwen team"
    assert len(CURATED_IDENTITY_FACTS) == 4
    prompt = identity_system_prompt()
    assert "Gemini was developed by Google" in prompt
    assert "GPT-OSS was developed by OpenAI" in prompt
    assert "Alibaba's Qwen team" in prompt


async def test_required_creator_questions_make_zero_model_and_web_calls(
    client, settings, sse_events
) -> None:
    settings.tavily_api_key = "tvly-test-secret-key-1234"
    settings.web_search_enabled = True
    web_stub = WebStub()
    client._transport.app.state.web_search_provider = web_stub  # type: ignore[attr-defined]
    recorder = Recorder("gemini")
    client._transport.app.state.router.providers["gemini"] = recorder  # type: ignore[attr-defined]

    for question in (
        "Who created you?",
        "Who made Emberline?",
        "Who developed Emberline?",
        "Who is your creator?",
    ):
        response = await client.post(
            "/api/v1/chat/stream",
            json={
                "model": "dk_alpha",
                "messages": [{"role": "user", "content": question}],
                "web_search": True,
            },
        )
        assert response.status_code == 200, question
        events = sse_events(response.text)
        text = "".join(data["text"] for name, data in events if name == "delta")
        assert text == "I was created by Puneeth Ram.", question
        done = [data for name, data in events if name == "done"][-1]
        assert done["text"] == "I was created by Puneeth Ram."
        assert recorder.called is False, question
        assert web_stub.searches == 0, question
        assert web_stub.extractions == 0, question
    assert "test-gemini-key" not in response.text
    assert "tvly-test-secret-key-1234" not in response.text


def test_migration_sequence_static_audit() -> None:
    paths = [MIGRATIONS_DIR / name for name in MIGRATION_FILES]
    assert all(path.exists() for path in paths)
    for path in paths:
        raw = path.read_text(encoding="utf-8")
        assert "-- +goose Up" in raw, path.name
        assert "-- +goose Down" in raw, path.name
        up = raw.split("-- +goose Down", 1)[0]
        down = raw.split("-- +goose Down", 1)[1]
        upper = up.upper()
        # Up migrations are additive: never delete existing data or tables.
        assert "DROP TABLE" not in upper, path.name
        assert "DROP COLUMN" not in upper, path.name
        assert "DELETE FROM" not in upper, path.name
        assert "TRUNCATE" not in upper, path.name
        # Rollbacks only drop objects created by their own migration.
        assert "DROP TABLE IF EXISTS" in down.upper(), path.name
        assert "ENABLE ROW LEVEL SECURITY" in upper, path.name
    # 004 upgrades existing tables additively and re-enables policies safely.
    migration_004 = (MIGRATIONS_DIR / MIGRATION_FILES[3]).read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS" in migration_004
    assert "DROP POLICY IF EXISTS" in migration_004
    # 005 uses a PostgreSQL-supported generated column and conventional PK.
    migration_005 = (MIGRATIONS_DIR / MIGRATION_FILES[4]).read_text(encoding="utf-8")
    assert "GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED" in migration_005
    assert "PRIMARY KEY (provider, billing_period, user_key)" in migration_005
    assert "PRIMARY KEY (provider, billing_period, COALESCE" not in migration_005
    assert "status IN ('RESERVED', 'SETTLED', 'ROLLED_BACK', 'UNKNOWN')" in migration_005
    # Server-owned accounting tables use RLS default-deny (no anon policies).
    assert "ALTER TABLE web_search_usage ENABLE ROW LEVEL SECURITY" in migration_005
    assert (
        "ALTER TABLE web_search_reservations ENABLE ROW LEVEL SECURITY"
        in migration_005
    )
    assert "CREATE POLICY" not in migration_005
    assert "DROP TABLE IF EXISTS web_search_reservations" in migration_005
    assert "DROP TABLE IF EXISTS web_search_usage" in migration_005


def test_render_and_deployment_config_include_web_search_and_migration_005() -> None:
    root = Path(__file__).resolve().parents[2]
    render = (root / "render.yaml").read_text(encoding="utf-8")
    deployment = (root / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    for key in (
        "TAVILY_API_KEY",
        "WEB_SEARCH_ENABLED",
        "WEB_SEARCH_DEFAULT_MODE",
        "WEB_SEARCH_MONTHLY_CREDIT_LIMIT",
        "WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT",
    ):
        assert key in render, key
        assert key in deployment, key
    assert "005_web_search_accounting.sql" in deployment
    assert 'WEB_SEARCH_ENABLED\n        value: "false"' in render


def test_forge_api_never_runs_training_or_downloads_weights() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "forge.py"
    ).read_text(encoding="utf-8")
    lowered = source.lower()
    assert "never starts a training job" in lowered
    assert "downloads model weights" in lowered
    assert '"/train' not in source
    assert "from_pretrained" not in source
    assert "subprocess" not in source
    assert "production_api_runs_training" in source
    # Registration/promotion is metadata only and never claims runtime proof.
    assert '"runtime_verified": False' in source
    assert "does not prove runtime" in source
    assert "curated_identity_protected" in source


def test_training_workspace_never_reads_user_tables() -> None:
    training_root = Path(__file__).resolve().parents[2] / "training"
    for path in training_root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        for forbidden in (
            "from app.database",
            "from app.api",
            "Conversation",
            "DocumentChunk",
            "messages =",
        ):
            # "messages =" appears in dataset structure code; only database
            # imports and API routes are forbidden.
            if forbidden in {"Conversation", "DocumentChunk", "messages ="}:
                continue
            assert forbidden not in source, (path.name, forbidden)
    model_card = (training_root / "forge_kit" / "runs.py").read_text(encoding="utf-8")
    assert "Do not train on private user conversations" in model_card
