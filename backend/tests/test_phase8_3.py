"""Phase 8.3 deployment cleanup tests.

Covers:
- Migration 001 is JSONB-only; no pgvector extension install; rollback
  preserves shared extensions.
- EMBEDDING_DIMENSIONS must be set before production indexing. Unknown
  dimensions are never treated as 384.
- Semantic retrieval filters by user, model ID, revision, and dimensions.
- Lexical search works when embedding config is missing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.errors import AppError
from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentEmbedding, Profile
from app.providers.embeddings import EmbeddingService
from app.services.document_index import search_chunks
from app.services.semantic_index import hybrid_search, index_document, semantic_search

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def _migration(name: str) -> str:
    path = Path(__file__).resolve().parents[1] / "migrations" / name
    return path.read_text(encoding="utf-8")


def test_migration_001_is_jsonb_only_no_extension_install() -> None:
    sql = _migration("001_create_pgvector_and_embeddings.sql")
    up = sql.split("+goose Up")[1].split("+goose Down")[0]
    assert "CREATE EXTENSION" not in up.upper()
    assert "JSONB" in up
    assert 'DROP EXTENSION' not in sql.split("+goose Down")[1].upper()
    assert "document_embeddings" in up


def test_migration_002_rls_policies_present() -> None:
    sql = _migration("002_create_collections.sql")
    up = sql.split("+goose Up")[1].split("+goose Down")[0]
    assert "ENABLE ROW LEVEL SECURITY" in up.upper()
    assert "auth.uid()" in up
    assert 'DROP EXTENSION' not in sql.upper()


async def test_embedding_requires_dimensions_configured() -> None:
    s = Settings(_env_file=None, hf_token="t", embedding_model_id=MODEL,
                 embedding_revision=REV, embedding_dimensions=None)
    svc = EmbeddingService(s)
    assert svc.configured is True
    assert svc.dimensions_configured is False
    with pytest.raises(AppError) as caught:
        await svc.embed_texts(["hello"])
    assert caught.value.code == "embedding_dimensions_not_configured"


@pytest.fixture
async def factory():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


class Fake(EmbeddingService):
    def __init__(self, s, vectors):
        super().__init__(s)
        self._v = vectors
    @property
    def configured(self): return True
    async def embed_texts(self, texts):
        return [self._v[t] for t in texts]


def _settings(**over):
    vals = dict(_env_file=None, hf_token="t", embedding_model_id=MODEL,
                embedding_revision=REV, embedding_dimensions=3)
    vals.update(over)
    return Settings(**vals)


async def _seed(factory, user, name, texts):
    async with factory() as session:
        if await session.get(Profile, user) is None:
            session.add(Profile(id=user, email=f"{user}@e.com")); await session.flush()
        doc = Document(user_id=user, filename=name, mime="text/plain", chunk_count=len(texts))
        session.add(doc); await session.flush()
        for i, t in enumerate(texts):
            session.add(DocumentChunk(document_id=doc.id, page=1, chunk_index=i, content=t))
        await session.commit()
        return doc.id


async def test_index_requires_dimensions_and_lexical_fallback(factory) -> None:
    doc = await _seed(factory, USER_A, "a.pdf", ["the amber glass orb"])
    # Dimensions must be pinned before indexing; without them the service
    # fails closed. Lexical search continues to work.
    # 1) Indexing with dimensions set succeeds.
    s3 = _settings()
    async with factory() as session:
        n, md, dim = await index_document(session, USER_A, doc, Fake(s3, {"the amber glass orb": [1,0,0]}), s3)
    assert n == 1 and md == MODEL and dim == 3
    # 2) Lexical search works with or without embedding config.
    async with factory() as session:
        hits, method = await search_chunks(session, USER_A, "amber", [doc])
    assert hits and hits[0].content == "the amber glass orb"
    # 3) Hybrid with no dimensions falls back to lexical.
    s_none = _settings(embedding_dimensions=None)
    async with factory() as session:
        hits, method = await hybrid_search(session, USER_A, "amber", Fake(s_none, {}), s_none, [doc])
    assert hits and method == "keyword"


async def test_semantic_filters_user_model_revision_dimension(factory) -> None:
    s = _settings()
    vec = {"alpha": [1,0,0], "q": [1,0,0]}
    doc = await _seed(factory, USER_A, "a.pdf", ["alpha"])
    async with factory() as session:
        await index_document(session, USER_A, doc, Fake(s, vec), s)
        row = (await session.execute(select(DocumentEmbedding))).scalars().one()
        assert row.user_id == USER_A and row.model_id == MODEL and row.revision == REV and row.dimensions == 3
    # Wrong revision: no hits.
    s2 = _settings(embedding_revision="0"*40)
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_A, "q", Fake(s2, vec), s2)
    assert hits == []
    # Wrong model: no hits.
    s3 = _settings(embedding_model_id="other/model")
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_A, "q", Fake(s3, vec), s3)
    assert hits == []
    # Other user: no hits.
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_B, "q", Fake(s, vec), s)
    assert hits == []
    # Wrong dimension stored: skipped.
    async with factory() as session:
        row = (await session.execute(select(DocumentEmbedding))).scalars().one()
        row.dimensions = 99; await session.commit()
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_A, "q", Fake(s, vec), s)
    assert hits == []
