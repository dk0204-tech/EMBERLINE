"""Tests for the SQL statement parser in _sql_statements.py."""

from pathlib import Path

from _sql_statements import extract_sql_statements

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def test_extracts_only_up_statements_from_real_migrations() -> None:
    for fname in (
        "001_create_pgvector_and_embeddings.sql",
        "002_create_collections.sql",
        "003_create_audio_transcriptions.sql",
    ):
        raw = (MIGRATIONS_DIR / fname).read_text(encoding="utf-8")
        statements = extract_sql_statements(raw)
        joined = " ".join(stmt.upper() for stmt in statements)
        # Down-section DROP statements must not appear in Up extraction
        # (except for DROP POLICY which is in the Up section).
        assert "DROP TABLE" not in joined, f"{fname}: DROP TABLE in Up statements"
        assert "DROP INDEX" not in joined, f"{fname}: DROP INDEX in Up statements"


def test_ignores_semicolon_inside_line_comment() -> None:
    raw = """-- +goose Up
-- a comment; with a semicolon
CREATE TABLE t (id int);
-- another; comment here
ALTER TABLE t ADD COLUMN x text;
-- +goose Down
DROP TABLE t;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 2
    assert stmts[0].startswith("CREATE TABLE")
    assert stmts[1].startswith("ALTER TABLE")


def test_ignores_semicolon_inside_block_comment() -> None:
    raw = """-- +goose Up
/* comment ; with semicolon */
CREATE TABLE t (id int);
/* multi
   line ; comment */
ALTER TABLE t ADD COLUMN x text;
-- +goose Down
DROP TABLE t;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 2
    assert stmts[0].startswith("CREATE TABLE")
    assert stmts[1].startswith("ALTER TABLE")


def test_ignores_semicolon_inside_string_literal() -> None:
    raw = """-- +goose Up
INSERT INTO t VALUES ('a;b'), ('c;d');
CREATE TABLE t (id int);
-- +goose Down
DROP TABLE t;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 2
    assert "VALUES" in stmts[0]
    assert stmts[1].startswith("CREATE TABLE")


def test_handles_escaped_single_quote() -> None:
    raw = """-- +goose Up
INSERT INTO t VALUES ('it''s a test; with semicolon');
CREATE TABLE t (id int);
-- +goose Down
DROP TABLE t;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 2
    assert "it''s" in stmts[0]


def test_handles_dollar_quoted_string() -> None:
    raw = """-- +goose Up
CREATE FUNCTION f() RETURNS void AS $$
BEGIN
  RAISE NOTICE 'hello; world';
END;
$$ LANGUAGE plpgsql;
CREATE TABLE t (id int);
-- +goose Down
DROP TABLE t;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 2
    assert "CREATE FUNCTION" in stmts[0]
    assert stmts[1].startswith("CREATE TABLE")


def test_multiple_statements_preserve_order() -> None:
    raw = """-- +goose Up
CREATE TABLE a (id int);
CREATE TABLE b (id int);
CREATE INDEX ix_a ON a (id);
ALTER TABLE a ENABLE ROW LEVEL SECURITY;
-- +goose Down
DROP TABLE a;
DROP TABLE b;
"""
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 4
    assert stmts[0].startswith("CREATE TABLE a")
    assert stmts[1].startswith("CREATE TABLE b")
    assert stmts[2].startswith("CREATE INDEX")
    assert stmts[3].startswith("ALTER TABLE")


def test_real_migration_001_statement_count() -> None:
    raw = (MIGRATIONS_DIR / "001_create_pgvector_and_embeddings.sql").read_text(encoding="utf-8")
    stmts = extract_sql_statements(raw)
    assert len(stmts) == 6
    assert stmts[0].strip().startswith("CREATE TABLE IF NOT EXISTS document_embeddings")
    assert stmts[3].strip().startswith("ALTER TABLE document_embeddings ENABLE ROW LEVEL SECURITY")
    assert stmts[5].strip().startswith("CREATE POLICY")
