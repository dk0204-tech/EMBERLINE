"""Phase 12.8 deterministic retrieval evaluation tests."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.services.retrieval_evaluation import run_evaluation


@pytest.mark.asyncio
async def test_retrieval_evaluation_metrics_and_isolation() -> None:
    settings = Settings(_env_file=None, database_url="", allow_guest=True)
    report = await run_evaluation(settings, mode="lexical")
    assert report["query_count"] == 5
    metrics = report["metrics"]
    assert metrics["precision_at_k"] >= 0.5
    assert metrics["recall_at_k"] >= 0.8
    assert metrics["mrr"] >= 0.8
    assert metrics["ndcg_at_k"] >= 0.8
    checks = report["checks"]
    assert checks["collection_isolation"] is True
    assert checks["project_scope_includes_attached_collection"] is True
    assert checks["owner_isolation"] is True
    assert checks["duplicate_suppression"] is True
    assert checks["citation_grounded"] is True
    assert "limitations" in report and "methodology" in report
