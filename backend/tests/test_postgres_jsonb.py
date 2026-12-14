"""Disposable PostgreSQL JSONB integration tests (Phase 8.3.1).

These tests run against a real PostgreSQL instance provided by the
environment variable ``TEST_DATABASE_URL`` (GitHub Actions service
container, or a locally running PostgreSQL). They do NOT require pgvector.

When the env var is absent the module skips cleanly. When present it:
* Executes the real migration 001 and 002 SQL files against a fresh
  schema created by the ORM baseline tables.
* Verifies the ``embedding`` column is JSONB (information_schema).
* Inserts and reads back JSON vectors.
* Exercises dimension mismatch rejection, revision matching, lexical
  full-text retrieval, JSONB semantic retrieval, and hybrid RRF.
* Tests RLS with a non-superuser role and a test-only ``auth.uid()``
  function. Application ownership tests are separate from RLS tests.

No production database is contacted.
"""

from __future__ import annotations

import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.database.base import Base
from app.database.models import (
    Document,
    DocumentChunk,
    DocumentCollection,
    DocumentEmbedding,
    Profile,
)
from app.providers.embeddings import EmbeddingService
from app.services.document_index import search_chunks
from app.services.semantic_index import (
    add_documents_to_collection,
    create_collection,
    hybrid_search,
    index_document,
    semantic_search,
)

_RAW_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_ASYNC_URL", "")
DSN = _RAW_URL.replace("postgresql+asyncpg://", "postgresql://", 1) if _RAW_URL else ""
ASYNC_URL = _RAW_URL.replace("postgresql://", "postgresql+asyncpg://", 1) if _RAW_URL else ""

pytestmark = pytest.mark.skipif(
    not DSN or not ASYNC_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL JSONB integration tests skipped.",
)

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"

def _settings(**over):
    vals = dict(
        _env_file=None,
        hf_token="t",
        embedding_model_id=MODEL,
        embedding_revision=REV,
        embedding_dimensions=3,
    )
    vals.update(over)
    return Settings(**vals)

class Fake(EmbeddingService):
    def __init__(self, s, vectors):
        super().__init__(s)
        self._v = vectors

    @property
    def configured(self):
        return True

    async def embed_texts(self, texts):
        return [self._v[t] for t in texts]

def _extract_sql_statements(raw: str) -> list[str]:
    """Extract executable SQL statements from a Goose migration file.

    Rules:
    - Goose markers ``+goose Up`` / ``+goose Down`` delimit the section.
    - Statements are separated by semicolons that are *not* inside
      line comments (``-- ...``) or block comments (``/* ... */``),
      or inside single-quoted PostgreSQL dollar-quoted strings.
    - The function returns only the executable statement text,
      preserving order.
    """
    up = raw.split("+goose Up")[1].split("+goose Down")[0]
    statements: list[str] = []
    current: list[str] = []
    i = 0
    while i < len(up):
        ch = up[i]
        # Track single-quoted strings (escape ``\`` inside quotes)
        if ch == "'":
            current.append(ch)
            i += 1
            while i < len(up):
                c = up[i]
                if c == "\\":
                    if i + 1 < len(up):
                        current.append(up[i:i+2])
                        i += 2
                        continue
                if c == "'":
                    current.append(c)
                    i += 1
                    break
                current.append(c)
                i += 1
            continue
        # Track PostgreSQL dollar-quoted strings: $$ ... $tag$ ...
        if ch == "$" and i + 1 < len(up) and up[i+1] == "$":
            j = i + 2
            tag_start = j
            while j < len(up) - 1:
                if up[j:j+1] == "$" and j + 1 < len(up) and up[j+1:j+2].isalpha():
                    k = j + 2
                    tag = up[tag_start:j+1]
                    close = up.find(f"${tag[1:]}$", k)
                    if close != -1:
                        i = close + len(f"${tag[1:]}$")
                        break
                j += 1
            else:
                i = j
            continue
        # Track line comments -- ...
        if ch == "-" and i + 1 < len(up) and up[i+1] == "-":
            while i < len(up) and up[i] != "\n":
                i += 1
            continue
        # Track block comments /* ... */
        if ch == "/" and i + 1 < len(up) and up[i+1] == "*":
            i += 2
            while i < len(up) - 1:
                if up[i] == "*" and up[i+1] == "/":
                    i += 2
                    break
                i += 1
            continue
        # Semicolon outside comments/strings ends the current statement
        if ch == ";":
            stmt = "".join(current).strip()
            if stmt:
                statements.append(stmt)
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    # Last statement (no trailing semicolon)
    stmt = "".join(current).strip()
    if stmt:
        statements.append(stmt)
    return statements

@pytest_asyncio.fixture(scope="module")
async def migrated_engine():
    """Create baseline tables via ORM, drop Phase 8 tables, run real migrations."""
    engine = create_async_engine(ASYNC_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        # Drop the ORM-created Phase 8 tables so migration SQL creates them.
        await conn.execute(
            text(
                "DROP TABLE IF EXISTS collection_documents, document_embeddings, "
                "document_collections CASCADE"
            )
        )
        migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
        # Test-only auth.uid() matching the Supabase contract:
        # reads the current user id from a session GUC.
        setup_statements = [
            "CREATE SCHEMA IF NOT EXISTS auth",
            """
            CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid AS $$
            BEGIN
                RETURN NULLIF(current_setting('app.current_user_id', true), '')::uuid;
            END;
            $$ LANGUAGE plpgsql STABLE
            """,
            # Non-superuser role used for RLS tests.
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='rls_tester') "
            "THEN CREATE ROLE rls_tester LOGIN PASSWORD 'rls_tester' NOSUPERUSER NOBYPASSRLS; END IF; END $$",
            "GRANT ALL ON ALL TABLES IN SCHEMA public TO rls_tester",
            "GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO rls_tester",
            "GRANT USAGE ON SCHEMA auth TO rls_tester",
            "GRANT EXECUTE ON FUNCTION auth.uid() TO rls_tester",
        ]
        for stmt in setup_statements:
            await conn.execute(text(stmt))
        for fname in ("001_create_pgvector_and_embeddings.sql", "002_create_collections.sql"):
            raw = (migrations_dir / fname).read_text(encoding="utf-8")
            for stmt in _extract_sql_statements(raw):
                await conn.execute(text(stmt))
        # Re-grant after migration DDL.
        await conn.execute(
            text("GRANT ALL ON ALL TABLES IN SCHEMA public TO rls_tester")
        )
    yield engine
    await engine.dispose()

@pytest_asyncio.fixture(scope="module")
async def factory(migrated_engine):
    return async_sessionmaker(migrated_engine, expire_on_commit=False)

async def _seed(factory, user: str, name: str, texts: list[str]) -> str:
    async with factory() as session:
        if await session.get(Profile, user) is None:
            session.add(Profile(id=user, email=f"{user}@example.com"))
            await session.flush()
        doc = Document(user_id=user, filename=name, mime="text/plain", chunk_count=len(texts))
        session.add(doc)
        await session.flush()
        for i, t in enumerate(texts):
            session.add(DocumentChunk(document_id=doc.id, page=1, chunk_index=i, content=t))
        await session.commit()
        return doc.id

async def test_embedding_column_is_jsonb(migrated_engine) -> None:
    async with migrated_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT data_type, udt_name FROM information_schema.columns "
                    "WHERE table_name='document_embeddings' AND column_name='embedding'"
                )
            ).fetchone()
        )
    assert row is not None
    # PostgreSQL reports JSONB as data_type='jsonb' (udt_name='jsonb').
    assert row[0] == "jsonb" or row[1] == "jsonb"

async def test_pg_insert_and_retrieve_vector(factory) -> None:
    s = _settings()
    vec = {"alpha text": [1.0, 0.0, 0.0], "beta text": [0.0, 1.0, 0.0]}
    doc = await _seed(factory, USER_A, "a.pdf", ["alpha text", "beta text"])
    async with factory() as session:
        count, model_id, dims = await index_document(session, USER_A, doc, Fake(s, vec), s)
    assert count == 2
    assert model_id == MODEL
    assert dims == 3
    async with factory() as session:
        rows = (
            await session.execute(select(DocumentEmbedding))
        ).scalars().all()
    assert len(rows) == 2
    assert {r.model_id for r in rows} == {MODEL}
    assert {r.revision for r in rows} == {REV}
    # JSON serialisation round-trip
    for r in rows:
        assert isinstance(r.embedding, list)
        assert len(r.embedding) == 3

async def test_pg_dimension_mismatch_rejected_and_revision(factory) -> None:
    s = _settings()
    vec = {"alpha": [1, 0, 0], "q": [1, 0, 0]}
    doc = await _seed(factory, USER_A, "dim.pdf", ["alpha"])
    async with factory() as session:
        await index_document(session, USER_A, doc, Fake(s, vec), s)
    # Corrupt the stored dimension; retrieval must skip.
    async with factory() as session:
        row = (
            await session.execute(
                select(DocumentEmbedding).where(DocumentEmbedding.document_id == doc)
            )
        ).scalars().one()
        row.dimensions = 99
        await session.commit()
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_A, "q", Fake(s, vec), s)
    assert hits == []
    # Restore, then revision mismatch must also yield no hits.
    async with factory() as session:
        row = (
            await session.execute(
                select(DocumentEmbedding).where(DocumentEmbedding.document_id == doc)
            )
        ).scalars().one()
        row.dimensions = 3
        await session.commit()
    s2 = _settings(embedding_revision="0" * 40)
    async with factory() as session:
        hits, _ = await semantic_search(session, USER_A, "q", Fake(s2, vec), s2)
    assert hits == []

async def test_pg_lexical_and_semantic_and_hybrid(factory) -> None:
    s = _settings()
    vectors = {
        "amber glass orb refracts light": [1.0, 0.0, 0.0],
        "unrelated finance text": [0.0, 1.0, 0.0],
        "amber glass": [1.0, 0.0, 0.0],
    }
    doc = await _seed(
        factory, USER_A, "pg.pdf",
        ["amber glass orb refracts light", "unrelated finance text"],
    )
    async with factory() as session:
        await index_document(session, USER_A, doc, Fake(s, vectors), s)
    # Lexical (PostgreSQL full-text)
    async with factory() as session:
        hits, method = await search_chunks(session, USER_A, "amber glass")
    assert method == "full_text"
    assert hits and hits[0].document_id == doc
    # Semantic (JSONB + Python cosine)
    async with factory() as session:
        hits, method = await semantic_search(session, USER_A, "amber glass", Fake(s, vectors), s)
    assert method == "semantic"
    assert hits[0].content == "amber glass orb refracts light"
    # Hybrid RRF
    async with factory() as session:
        hits, method = await hybrid_search(session, USER_A, "amber glass", Fake(s, vectors), s)
    assert method == "hybrid"
    assert hits[0].content == "amber glass orb refracts light"

async def test_pg_collection_membership_cross_user(factory) -> None:
    mine = await _seed(factory, USER_A, "mine.pdf", ["mine text"])
    foreign = await _seed(factory, USER_B, "foreign.pdf", ["foreign text"])
    async with factory() as session:
        coll = await create_collection(session, USER_A, "Research")
        cid = coll.id
        ids = await add_documents_to_collection(session, USER_A, cid, [mine])
        assert ids == [mine]
        with pytest.raises(Exception):
            await add_documents_to_collection(session, USER_A, cid, [foreign])

async def test_pg_rls_policies_enforced(migrated_engine) -> None:
    """RLS with a non-superuser role; superuser/service-role path is not used here."""
    # Insert two users' embeddings as the owner (superuser setup path).
    factory = async_sessionmaker(migrated_engine, expire_on_commit=False)
    s = _settings()
    vec = {"a1": [1, 0, 0], "b1": [0, 1, 0]}
    doc_a = await _seed(factory, USER_A, "rls-a.pdf", ["a1"])
    doc_b = await _seed(factory, USER_B, "rls-b.pdf", ["b1"])
    async with factory() as session:
        await index_document(session, USER_A, doc_a, Fake(s, vec), s)
        await index_document(session, USER_B, doc_b, Fake(s, vec), s)

    rls_dsn = DSN.replace(
        "postgres:postgres@", "rls_tester:rls_tester@", 1
    )
    conn = await asyncpg.connect(rls_dsn)
    try:
        # As USER_A via the test auth.uid() GUC: only A's row is visible.
        await conn.execute("SELECT set_config('app.current_user_id', $1, false)", USER_A)
        rows = await conn.fetch("SELECT user_id::text AS u FROM document_embeddings")
        assert {r["u"] for r in rows} == {USER_A}
        # As USER_B: only B's row is visible.
        await conn.execute("SELECT set_config('app.current_user_id', $1, false)", USER_B)
        rows = await conn.fetch("SELECT user_id::text AS u FROM document_embeddings")
        assert {r["u"] for r in rows} == {USER_B}
        # With no user set, no rows.
        await conn.execute("SELECT set_config('app.current_user_id', '', false)")
        rows = await conn.fetch("SELECT user_id::text AS u FROM document_embeddings")
        assert rows == []
    finally:
        await conn.close()