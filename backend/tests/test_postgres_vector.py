"""Isolated PostgreSQL + pgvector integration tests.

These tests require:
- ``initdb`` and ``pg_ctl`` binaries (via embedded_postgres or system PG)
- The ``vector`` extension available in the PostgreSQL installation

When either is missing the test module skips cleanly with a clear reason.
SQLite tests never stand in for PostgreSQL vector or RLS correctness. No
production database is contacted; the server runs on a random local port in
a temporary directory.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy.pool import NullPool

from _sql_statements import extract_sql_statements

from app.core.config import Settings
from app.database.base import Base
from app.database.models import Document, DocumentChunk, Profile
from app.services.document_index import search_chunks


def find_postgres_binaries() -> tuple[Path | None, Path | None]:
    """Find initdb and pg_ctl in PATH or the venv's embedded_postgres."""
    initdb = shutil.which("initdb")
    pg_ctl = shutil.which("pg_ctl")
    if initdb and pg_ctl:
        return Path(initdb), Path(pg_ctl)
    # Probe the project's venv copy (may be incomplete on this machine).
    candidates = list(Path(__file__).resolve().parents[1].glob(".venv/Lib/site-packages/embedded_postgres/pginstall/bin"))
    for base in candidates:
        initdb_p = base / "initdb.exe"
        pg_ctl_p = base / "pg_ctl.exe"
        if initdb_p.exists():
            return initdb_p, (pg_ctl_p if pg_ctl_p.exists() else None)
    return (Path(initdb) if initdb else None), (Path(pg_ctl) if pg_ctl else None)


def _postgres_sharedir(initdb: Path | None) -> Path | None:
    if initdb is None:
        return None
    config = initdb.parent / ("pg_config.exe" if initdb.suffix.lower() == ".exe" else "pg_config")
    try:
        result = subprocess.run(
            [str(config), "--sharedir"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except Exception:  # noqa: BLE001 - fall back to path probe
        pass
    return initdb.resolve().parent.parent / "share"


INITDB, PG_CTL = find_postgres_binaries()
PG_AVAILABLE = INITDB is not None and PG_CTL is not None and PG_CTL.exists()
_SHAREDIR = _postgres_sharedir(INITDB)
VECTOR_AVAILABLE = bool(
    _SHAREDIR and (_SHAREDIR / "extension" / "vector.control").exists()
)

pytestmark = [
    pytest.mark.skipif(
        not PG_AVAILABLE,
        reason="Isolated PostgreSQL binaries not available (initdb/pg_ctl missing).",
    ),
    pytest.mark.skipif(
        not VECTOR_AVAILABLE,
        reason=(
            "PostgreSQL 'vector' extension is not installed in this PostgreSQL "
            "installation; pgvector integration prerequisites are unavailable."
        ),
    ),
]


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest_asyncio.fixture(scope="function")
async def pg_dsn():
    """Start a disposable PostgreSQL in a temp dir; stop it after the module."""
    tmp = Path(tempfile.mkdtemp(prefix="emberline-pg-"))
    port = _free_port()
    data_dir = tmp / "data"
    try:
        subprocess.run(
            [
                str(INITDB),
                "-D",
                str(data_dir),
                "-U",
                "postgres",
                "-A",
                "trust",
                "--no-instructions",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        subprocess.run(
            [str(PG_CTL), "-D", str(data_dir), "-l", str(tmp / "pg.log"),
             "-o", f"-p {port} -c listen_addresses=127.0.0.1", "start"],
            check=True, capture_output=True, timeout=60,
        )
        dsn = f"postgresql://postgres@127.0.0.1:{port}/postgres"
        # Wait until ready.
        for _ in range(50):
            try:
                conn = await asyncpg.connect(dsn)
                await conn.close()
                break
            except OSError:
                await asyncio.sleep(0.2)
        else:
            raise RuntimeError("PostgreSQL did not become ready")
        yield dsn
    finally:
        try:
            subprocess.run(
                [str(PG_CTL), "-D", str(data_dir), "-m", "fast", "stop"],
                capture_output=True, timeout=60,
            )
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)


async def test_pgvector_extension_and_distance(pg_dsn: str) -> None:
    conn = await asyncpg.connect(pg_dsn)
    try:
        await conn.execute("CREATE SCHEMA IF NOT EXISTS extensions")
        await conn.execute('CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions')
        await conn.execute("CREATE TABLE t (id int primary key, v extensions.vector(3))")
        await conn.execute("INSERT INTO t VALUES (1, '[1,0,0]'), (2, '[0,1,0]')")
        rows = await conn.fetch("SELECT id FROM t ORDER BY v <=> '[1,0,0]'::extensions.vector(3)")
        assert [row["id"] for row in rows] == [1, 2]
        with pytest.raises(asyncpg.exceptions.DataError):
            await conn.execute("INSERT INTO t VALUES (3, '[1,0]')")  # wrong dimension
    finally:
        await conn.close()


async def test_migrations_vector_insert_and_ownership(pg_dsn: str) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    # Execute the REAL migration files (not Base.metadata.create_all).
    # Migration 001 expects profiles/documents/document_chunks to exist, so
    # create the pre-existing tables via ORM first, then run the SQL files.
    engine_url = pg_dsn.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(engine_url, poolclass=NullPool)
    async with engine.begin() as ac:
        await ac.run_sync(Base.metadata.create_all)
        # Drop the ORM-created embedding/collection tables so the migration
        # SQL itself creates them — this proves the SQL, not the ORM.
        await ac.execute(__import__("sqlalchemy").text(
            "DROP TABLE IF EXISTS collection_documents, document_embeddings, "
            "document_collections CASCADE"
        ))
        migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
        for fname in ("001_create_pgvector_and_embeddings.sql", "002_create_collections.sql"):
            raw = (migrations_dir / fname).read_text(encoding="utf-8")
            up_sql = raw.split("+goose Up")[1].split("+goose Down")[0]
            for statement in extract_sql_statements(up_sql):
                cleaned = statement.strip()
                if not cleaned or cleaned.startswith("--"):
                    # Strip leading comment lines but keep the real statement.
                    lines = [l for l in cleaned.splitlines() if not l.strip().startswith("--")]
                    cleaned = "\n".join(lines).strip()
                    if not cleaned:
                        continue
                await ac.execute(__import__("sqlalchemy").text(cleaned))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_a = "11111111-1111-4111-8111-111111111111"
    user_b = "22222222-2222-4222-8222-222222222222"
    async with factory() as session:
        session.add_all([
            Profile(id=user_a, email="a@example.com"),
            Profile(id=user_b, email="b@example.com"),
        ])
        await session.flush()
        doc_a = Document(user_id=user_a, filename="a.pdf", mime="text/plain", chunk_count=1)
        doc_b = Document(user_id=user_b, filename="b.pdf", mime="text/plain", chunk_count=1)
        session.add_all([doc_a, doc_b])
        await session.flush()
        session.add_all([
            DocumentChunk(document_id=doc_a.id, page=1, chunk_index=0, content="amber glass orb"),
            DocumentChunk(document_id=doc_b.id, page=1, chunk_index=0, content="amber secret"),
        ])
        await session.commit()
        hits, method = await search_chunks(session, user_a, "amber glass")
        assert method == "full_text"
        assert {h.document_id for h in hits} == {doc_a.id}
    await engine.dispose()
