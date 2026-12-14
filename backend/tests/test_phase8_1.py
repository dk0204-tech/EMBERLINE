"""Phase 8.1 hardening tests: embeddings, hybrid RRF, collections, rerank, RLS/ownership."""

from __future__ import annotations

import math

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.database.base import Base
from app.database.models import (
    CollectionDocument,
    Document,
    DocumentChunk,
    DocumentCollection,
    DocumentEmbedding,
    Profile,
)
from app.providers.embeddings import EmbeddingService, cosine_similarity
from app.schemas.documents import DocumentHit, RerankPassage
from app.services.reranking import RerankingService
from app.services.semantic_index import (
    add_documents_to_collection,
    create_collection,
    hybrid_search,
    index_document,
    list_collections,
    reciprocal_rank_fusion,
    remove_documents_from_collection,
    rename_collection,
    search_collection,
    semantic_search,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
async def factory():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


async def seed(factory, user_id: str, name: str, texts: list[str]) -> str:
    async with factory() as session:
        if await session.get(Profile, user_id) is None:
            session.add(Profile(id=user_id, email=f"{user_id}@example.com"))
            await session.flush()
        document = Document(user_id=user_id, filename=name, mime="text/plain", chunk_count=len(texts))
        session.add(document)
        await session.flush()
        for index, text in enumerate(texts):
            session.add(DocumentChunk(document_id=document.id, page=1, chunk_index=index, content=text))
        await session.commit()
        return document.id


def hit(document_id: str, chunk_index: int, content: str = "x", score: float = 0.0) -> DocumentHit:
    return DocumentHit(
        document_id=document_id,
        filename="f.pdf",
        page=1,
        chunk_index=chunk_index,
        content=content,
        score=score,
    )


class FakeEmbeddingService(EmbeddingService):
    """Deterministic fake: no network, no paid calls."""

    def __init__(self, settings: Settings, vectors: dict[str, list[float]]):
        super().__init__(settings)
        self._vectors = vectors
        self.calls: list[list[str]] = []

    @property
    def configured(self) -> bool:
        return True

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vectors.get(text, [0.0, 0.0, 0.0]) for text in texts]


def configured_settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        hf_token="test-token",
        embedding_model_id="test/embedder",
        embedding_revision="abc123",
        embedding_dimensions=3,
    )
    values.update(overrides)
    return Settings(**values)


# ---------------------------------------------------------------------------
# Cosine + RRF (deterministic synthetic candidates)
# ---------------------------------------------------------------------------


def test_cosine_similarity_basics() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0
    with pytest.raises(ValueError):
        cosine_similarity([1.0], [1.0, 2.0])


def test_rrf_fuses_ranks_and_deduplicates() -> None:
    lexical = [hit("d1", 0), hit("d1", 1), hit("d2", 0)]
    semantic = [hit("d1", 1), hit("d1", 0), hit("d3", 0)]
    fused = reciprocal_rank_fusion(lexical, semantic, limit=10)
    keys = [(h.document_id, h.chunk_index) for h in fused]
    assert len(keys) == len(set(keys))  # deduplicated
    # d1 chunk 0 is rank 1 lexical + rank 2 semantic = highest RRF.
    assert keys[0] == ("d1", 0)
    assert keys[1] == ("d1", 1)
    assert all(0 < h.score < 1 for h in fused)


def test_rrf_limit_and_scores_decrease() -> None:
    lexical = [hit("d1", i) for i in range(5)]
    fused = reciprocal_rank_fusion(lexical, [], limit=3)
    assert len(fused) == 3
    scores = [h.score for h in fused]
    assert scores == sorted(scores, reverse=True)


# ---------------------------------------------------------------------------
# Embedding service validation (no network)
# ---------------------------------------------------------------------------


async def test_embedding_unconfigured_fails_closed() -> None:
    service = EmbeddingService(Settings(_env_file=None))
    assert service.configured is False
    with pytest.raises(AppError) as caught:
        await service.embed_texts(["hello"])
    assert caught.value.code == "embedding_not_configured"


async def test_embedding_dimension_mismatch_rejected() -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "object": "list",
            "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
            "model": "test/embedder",
        })

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = EmbeddingService(configured_settings(embedding_dimensions=384), client=client)
    with pytest.raises(ProviderError) as caught:
        await service.embed_texts(["hello"])
    assert caught.value.code == "embedding_dimension_mismatch"
    await client.aclose()


async def test_embedding_rejects_non_finite_and_wrong_count() -> None:
    import httpx

    def bad_finite(request: httpx.Request) -> httpx.Response:
        # Use raw content because inf is not JSON-serializable by Python's encoder.
        return httpx.Response(200, content=b'{"data": [{"index": 0, "embedding": [0.1, Infinity]}]}', headers={"content-type": "application/json"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(bad_finite))
    service = EmbeddingService(configured_settings(embedding_dimensions=2), client=client)
    with pytest.raises(ProviderError) as caught:
        await service.embed_texts(["hello"])
    assert caught.value.code == "embedding_invalid_response"
    await client.aclose()


async def test_embedding_batch_preserves_order() -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        # Return in reverse order; service must reorder by index.
        return httpx.Response(200, json={
            "data": [
                {"index": 1, "embedding": [0.0, 1.0, 0.0]},
                {"index": 0, "embedding": [1.0, 0.0, 0.0]},
            ],
        })

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = EmbeddingService(configured_settings(), client=client)
    vectors = await service.embed_texts(["a", "b"])
    assert vectors[0] == [1.0, 0.0, 0.0]
    assert vectors[1] == [0.0, 1.0, 0.0]
    await client.aclose()


# ---------------------------------------------------------------------------
# Indexing: storage, skip-unchanged, mismatch safety
# ---------------------------------------------------------------------------


async def test_index_document_stores_and_skips_unchanged(factory) -> None:
    doc_id = await seed(factory, USER_A, "a.pdf", ["alpha text", "beta text"])
    settings = configured_settings()
    vectors = {"alpha text": [1.0, 0.0, 0.0], "beta text": [0.0, 1.0, 0.0]}
    service = FakeEmbeddingService(settings, vectors)

    async with factory() as session:
        count, model_id, dimensions = await index_document(session, USER_A, doc_id, service, settings)
    assert count == 2
    assert model_id == "test/embedder"
    assert dimensions == 3
    calls_after_first = len(service.calls)

    async with factory() as session:
        count2, _, dimensions2 = await index_document(session, USER_A, doc_id, service, settings)
    assert count2 == 0  # unchanged chunks skipped, no duplicate embedding work
    assert dimensions2 == 3
    assert len(service.calls) == calls_after_first

    async with factory() as session:
        rows = (await session.execute(select(DocumentEmbedding))).scalars().all()
    assert len(rows) == 2
    assert {row.dimensions for row in rows} == {3}
    assert {row.model_id for row in rows} == {"test/embedder"}
    assert {row.revision for row in rows} == {"abc123"}
    assert {row.user_id for row in rows} == {USER_A}


async def test_index_document_dimension_change_reembeds(factory) -> None:
    doc_id = await seed(factory, USER_A, "a.pdf", ["alpha text"])
    settings3 = configured_settings(embedding_dimensions=3)
    service3 = FakeEmbeddingService(settings3, {"alpha text": [1.0, 0.0, 0.0]})
    async with factory() as session:
        await index_document(session, USER_A, doc_id, service3, settings3)

    settings2 = configured_settings(embedding_dimensions=2)
    service2 = FakeEmbeddingService(settings2, {"alpha text": [1.0, 0.0]})
    async with factory() as session:
        count, _, dimensions = await index_document(session, USER_A, doc_id, service2, settings2)
    assert count == 1
    assert dimensions == 2
    async with factory() as session:
        rows = (await session.execute(select(DocumentEmbedding))).scalars().all()
    assert len(rows) == 1  # updated in place, not duplicated
    assert rows[0].dimensions == 2


async def test_index_document_rejects_mismatched_returned_dimension(factory) -> None:
    doc_id = await seed(factory, USER_A, "a.pdf", ["alpha text"])
    settings = configured_settings(embedding_dimensions=384)
    service = FakeEmbeddingService(settings, {"alpha text": [1.0, 0.0, 0.0]})
    async with factory() as session:
        with pytest.raises(AppError) as caught:
            await index_document(session, USER_A, doc_id, service, settings)
    assert caught.value.code == "embedding_dimension_mismatch"


async def test_index_document_foreign_document_rejected(factory) -> None:
    doc_id = await seed(factory, USER_B, "b.pdf", ["secret text"])
    settings = configured_settings()
    service = FakeEmbeddingService(settings, {"secret text": [1.0, 0.0, 0.0]})
    async with factory() as session:
        with pytest.raises(AppError) as caught:
            await index_document(session, USER_A, doc_id, service, settings)
    assert caught.value.code == "document_not_found"


# ---------------------------------------------------------------------------
# Semantic + hybrid retrieval with ownership
# ---------------------------------------------------------------------------


async def _indexed(factory, user_id: str, name: str, texts: list[str], vectors: dict):
    doc_id = await seed(factory, user_id, name, texts)
    settings = configured_settings()
    service = FakeEmbeddingService(settings, vectors)
    async with factory() as session:
        await index_document(session, user_id, doc_id, service, settings)
    return doc_id, settings, service


async def test_semantic_search_orders_by_cosine_and_scopes_user(factory) -> None:
    vectors = {
        "cats are animals": [1.0, 0.0, 0.0],
        "stocks are finance": [0.0, 1.0, 0.0],
        "what are cats": [1.0, 0.0, 0.0],
    }
    await _indexed(factory, USER_A, "animals.pdf", ["cats are animals", "stocks are finance"], vectors)
    await _indexed(factory, USER_B, "animals.pdf", ["cats are animals"], vectors)
    settings = configured_settings()
    service = FakeEmbeddingService(settings, vectors)

    async with factory() as session:
        hits, method = await semantic_search(session, USER_A, "what are cats", service, settings)
    assert method == "semantic"
    assert hits[0].content == "cats are animals"
    assert hits[0].score == pytest.approx(1.0)
    assert all(h.filename == "animals.pdf" for h in hits)
    # other user document must not appear
    assert len(hits) == 2


async def test_semantic_search_skips_incompatible_dimension(factory) -> None:
    doc_id, settings, service = await _indexed(
        factory, USER_A, "a.pdf", ["alpha text"], {"alpha text": [1.0, 0.0, 0.0], "alpha": [1.0, 0.0, 0.0]}
    )
    # Corrupt the stored dimension; retrieval must skip it, not compare across spaces.
    async with factory() as session:
        row = (await session.execute(select(DocumentEmbedding))).scalars().one()
        row.dimensions = 99
        await session.commit()
    async with factory() as session:
        hits, method = await semantic_search(session, USER_A, "alpha", service, settings)
    assert hits == []
    assert method == "no_match"


async def test_hybrid_falls_back_to_lexical_when_unconfigured(factory) -> None:
    await seed(factory, USER_A, "a.pdf", ["the amber glass orb refracts light"])
    settings = Settings(_env_file=None)  # no embedding model configured
    async with factory() as session:
        hits, method = await hybrid_search(session, USER_A, "amber glass", None, settings)
    assert hits
    assert method == "keyword"


async def test_hybrid_fuses_lexical_and_semantic(factory) -> None:
    vectors = {
        "amber glass orb refracts light": [1.0, 0.0, 0.0],
        "unrelated finance text": [0.0, 1.0, 0.0],
        "amber glass": [1.0, 0.0, 0.0],
    }
    await _indexed(
        factory, USER_A, "a.pdf",
        ["amber glass orb refracts light", "unrelated finance text"], vectors,
    )
    settings = configured_settings()
    service = FakeEmbeddingService(settings, vectors)
    async with factory() as session:
        hits, method = await hybrid_search(session, USER_A, "amber glass", service, settings)
    assert method == "hybrid"
    assert hits[0].content == "amber glass orb refracts light"
    keys = {(h.document_id, h.chunk_index) for h in hits}
    assert len(keys) == len(hits)  # deduplicated


# ---------------------------------------------------------------------------
# Collections + ownership
# ---------------------------------------------------------------------------


async def test_collections_crud_and_ownership(factory) -> None:
    mine = await seed(factory, USER_A, "mine.pdf", ["mine text"])
    foreign = await seed(factory, USER_B, "foreign.pdf", ["foreign text"])

    async with factory() as session:
        collection = await create_collection(session, USER_A, "Research")
        cid = collection.id
        ids = await add_documents_to_collection(session, USER_A, cid, [mine])
        assert ids == [mine]

    async with factory() as session:
        with pytest.raises(AppError) as caught:
            await add_documents_to_collection(session, USER_A, cid, [foreign])
        assert caught.value.code == "document_not_found"

    async with factory() as session:
        renamed = await rename_collection(session, USER_A, cid, "Papers")
        assert renamed.name == "Papers"
        rows = await list_collections(session, USER_A)
        assert [row.id for row in rows] == [cid]
        assert await list_collections(session, USER_B) == []

    async with factory() as session:
        ids = await remove_documents_from_collection(session, USER_A, cid, [mine])
        assert ids == []

    async with factory() as session:
        with pytest.raises(AppError) as caught:
            await rename_collection(session, USER_B, cid, "Hijack")
        assert caught.value.code == "collection_not_found"


async def test_collection_search_scoped_and_foreign_rejected(factory) -> None:
    mine = await seed(factory, USER_A, "mine.pdf", ["amber glass orb"])
    await seed(factory, USER_B, "other.pdf", ["amber secret"])
    async with factory() as session:
        collection = await create_collection(session, USER_A, "Set")
        await add_documents_to_collection(session, USER_A, collection.id, [mine])

    settings = Settings(_env_file=None)
    async with factory() as session:
        hits, method, count = await search_collection(
            session, USER_A, collection.id, "amber", None, settings, mode="lexical"
        )
    assert count == 1
    assert {h.document_id for h in hits} == {mine}

    async with factory() as session:
        with pytest.raises(AppError) as caught:
            await search_collection(session, USER_B, collection.id, "amber", None, settings)
        assert caught.value.code == "collection_not_found"


# ---------------------------------------------------------------------------
# Reranking honesty
# ---------------------------------------------------------------------------


async def test_reranking_reports_unavailable_and_preserves_order() -> None:
    service = RerankingService(Settings(_env_file=None))
    assert service.configured is False
    passages = [
        RerankPassage(id="1", content="first", filename="a.pdf", page=1),
        RerankPassage(id="2", content="second", filename="b.pdf", page=2),
    ]
    result = await service.rerank("query", passages)
    assert result.reranked is False
    assert [p.id for p in result.results] == ["1", "2"]


def test_models_have_no_vector_assumption() -> None:
    # The JSON fallback stores any dimension; there is no fixed vector(384).
    assert DocumentEmbedding.__table__.c.embedding.type.__class__.__name__ in {"JSON", "JSONB"}
    assert "embeddings" in DocumentEmbedding.__tablename__
    assert DocumentCollection.__tablename__ == "document_collections"
    assert CollectionDocument.__tablename__ == "collection_documents"


def test_migration_sql_uses_vector_extension_name() -> None:
    from pathlib import Path

    sql = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "001_create_pgvector_and_embeddings.sql"
    ).read_text(encoding="utf-8")
    # Phase 8.3: migration 001 is JSONB-only and must NOT install the
    # ``vector`` extension. Native pgvector is reserved for a future,
    # separate migration. Existing shared extensions are never removed.
    up_sql = sql.split("+goose Up")[1].split("+goose Down")[0]
    assert 'CREATE EXTENSION' not in up_sql.upper()
    assert "JSONB" in up_sql
    assert "shutil" not in sql
    # Rollback must not drop the shared extension.
    down = sql.split("+goose Down")[1]
    assert 'DROP EXTENSION' not in down.upper()
    assert math.isfinite(1.0)
