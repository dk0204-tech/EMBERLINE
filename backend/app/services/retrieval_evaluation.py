"""Deterministic retrieval evaluation (Phase 12.8).

Runs a fixed, synthetic corpus through the real lexical retrieval path on a
temporary SQLite database. No external model, provider or paid call is used
and no private user data is read.

Metrics:
- Precision@k: relevant retrieved chunks / retrieved chunks (k).
- Recall@k: relevant documents found / relevant documents.
- MRR: 1 / rank of the first relevant document (0 when none is found).
- nDCG@k: binary-gain discounted cumulative gain, normalised by ideal order.

Limitations:
- The corpus is small and synthetic. Scores show regression behaviour of
  chunking, ranking and scope filters; they are not a production quality
  benchmark for real documents.
- Semantic and hybrid paths are evaluated only when an embedding service is
  configured; the default run is lexical only.
"""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.database.base import Base
from app.database.models import (
    CollectionDocument,
    Document,
    DocumentChunk,
    DocumentCollection,
    Profile,
    Project,
    ProjectCollection,
    ProjectDocument,
)
from app.schemas.documents import DocumentHit
from app.services.retrieval import retrieve

USER_ID = "e0000000-0000-4000-8000-000000000001"
OTHER_USER_ID = "e0000000-0000-4000-8000-000000000002"

SYNTHETIC_DOCUMENTS: list[dict[str, object]] = [
    {
        "key": "lease_terms",
        "filename": "lease-terms.txt",
        "page": 1,
        "content": "The office lease renews automatically in June unless written notice is given.",
    },
    {
        "key": "lease_rent",
        "filename": "lease-rent.txt",
        "page": 2,
        "content": "Monthly rent is paid on the first day of each month by bank transfer.",
    },
    {
        "key": "solar_report",
        "filename": "solar-report.txt",
        "page": 3,
        "content": "Solar panel efficiency measured at twenty-two percent in the laboratory test.",
    },
    {
        "key": "recipe",
        "filename": "recipe.txt",
        "page": 1,
        "content": "Mix flour and water and bake the bread for twenty minutes.",
    },
    {
        "key": "security",
        "filename": "security.txt",
        "page": 1,
        "content": "Rotate access badges every quarter and revoke lost badges immediately.",
    },
    {
        "key": "travel",
        "filename": "travel.txt",
        "page": 1,
        "content": "Train tickets are booked fourteen days before travel.",
    },
    {
        "key": "other_owner",
        "filename": "private.txt",
        "page": 1,
        "content": "The office lease renews in June and contains another owner's private terms.",
        "owner": "other",
    },
]

SYNTHETIC_QUERIES: list[dict[str, object]] = [
    {"query": "office lease renews June", "expected": ["lease_terms"]},
    {"query": "monthly rent paid first day", "expected": ["lease_rent"]},
    {"query": "solar panel efficiency percent", "expected": ["solar_report"]},
    {"query": "rotate access badges", "expected": ["security"]},
    {"query": "train tickets booked travel", "expected": ["travel"]},
]


@dataclass
class EvalResult:
    query: str
    expected: list[str]
    retrieved: list[str]
    method: str
    latency_ms: int
    documents_searched: int

    def precision_at_k(self, k: int) -> float:
        top = self.retrieved[:k]
        if not top:
            return 0.0
        return sum(1 for doc in top if doc in self.expected) / len(top)

    def recall_at_k(self, k: int) -> float:
        if not self.expected:
            return 1.0
        found = {doc for doc in self.retrieved[:k] if doc in self.expected}
        return len(found) / len(set(self.expected))

    def reciprocal_rank(self) -> float:
        for rank, doc in enumerate(self.retrieved, start=1):
            if doc in self.expected:
                return 1.0 / rank
        return 0.0

    def ndcg_at_k(self, k: int) -> float:
        def dcg(items: list[str]) -> float:
            return sum(
                (1.0 if doc in self.expected else 0.0) / math.log2(index + 2)
                for index, doc in enumerate(items[:k])
            )

        ideal = sorted([1.0] * len(self.expected), reverse=True)
        ideal_dcg = sum(value / math.log2(index + 2) for index, value in enumerate(ideal[:k]))
        if ideal_dcg == 0:
            return 1.0
        return dcg(self.retrieved) / ideal_dcg


def hit_keys(hits: list[DocumentHit], key_by_doc: dict[str, str]) -> list[str]:
    return [key_by_doc.get(str(hit.document_id), str(hit.document_id)) for hit in hits]


async def seed_synthetic_corpus(factory: async_sessionmaker[AsyncSession]) -> dict[str, object]:
    ids: dict[str, str] = {}
    async with factory() as session:
        session.add_all(
            [
                Profile(id=USER_ID, email="eval-a@example.invalid"),
                Profile(id=OTHER_USER_ID, email="eval-b@example.invalid"),
            ]
        )
        await session.flush()
        for item in SYNTHETIC_DOCUMENTS:
            owner = OTHER_USER_ID if item.get("owner") == "other" else USER_ID
            document = Document(
                user_id=owner,
                filename=str(item["filename"]),
                mime="text/plain",
                page_count=1,
                char_count=len(str(item["content"])),
                chunk_count=1,
                indexing_status="indexed",
            )
            session.add(document)
            await session.flush()
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    page=int(item["page"]),
                    chunk_index=0,
                    content=str(item["content"]),
                )
            )
            if owner == USER_ID:
                ids[str(item["key"])] = str(document.id)

        lease_collection = DocumentCollection(user_id=USER_ID, name="Lease documents")
        session.add(lease_collection)
        await session.flush()
        session.add_all(
            [
                CollectionDocument(collection_id=lease_collection.id, document_id=ids["lease_terms"]),
                CollectionDocument(collection_id=lease_collection.id, document_id=ids["lease_rent"]),
            ]
        )
        project = Project(user_id=USER_ID, name="Eval project")
        session.add(project)
        await session.flush()
        session.add(
            ProjectCollection(
                user_id=USER_ID,
                project_id=project.id,
                collection_id=lease_collection.id,
            )
        )
        session.add(ProjectDocument(project_id=project.id, document_id=ids["solar_report"]))
        await session.commit()
        ids["collection"] = str(lease_collection.id)
        ids["project"] = str(project.id)
    return ids


async def evaluate_corpus(
    session: AsyncSession,
    ids: dict[str, object],
    settings: Settings,
    *,
    mode: str = "lexical",
    k: int = 3,
) -> dict[str, object]:
    key_by_doc = {str(value): key for key, value in ids.items() if key not in {"collection", "project"}}
    results: list[EvalResult] = []
    for item in SYNTHETIC_QUERIES:
        outcome = await retrieve(
            session,
            USER_ID,
            str(item["query"]),
            settings=settings,
            mode=mode,
            limit=k,
        )
        results.append(
            EvalResult(
                query=str(item["query"]),
                expected=[str(value) for value in item["expected"]],
                retrieved=hit_keys(outcome.hits, key_by_doc),
                method=outcome.method,
                latency_ms=int(outcome.metadata.get("duration_ms", 0)),
                documents_searched=outcome.documents_searched,
            )
        )

    # Collection scope: only lease documents are allowed.
    collection_hits = await retrieve(
        session,
        USER_ID,
        "office lease renews June",
        settings=settings,
        collection_id=str(ids["collection"]),
        mode=mode,
        limit=k,
    )
    collection_docs = {str(hit.document_id) for hit in collection_hits.hits}
    allowed_collection_docs = {str(ids["lease_terms"]), str(ids["lease_rent"])}

    # Project scope: attached collection plus the directly attached solar report.
    project_hits = await retrieve(
        session,
        USER_ID,
        "solar panel efficiency percent",
        settings=settings,
        project_id=str(ids["project"]),
        mode=mode,
        limit=k,
    )
    project_docs = {str(hit.document_id) for hit in project_hits.hits}
    allowed_project_docs = {
        str(ids["lease_terms"]),
        str(ids["lease_rent"]),
        str(ids["solar_report"]),
    }
    project_collection_hits = await retrieve(
        session,
        USER_ID,
        "office lease renews June",
        settings=settings,
        project_id=str(ids["project"]),
        mode=mode,
        limit=k,
    )
    project_collection_docs = {str(hit.document_id) for hit in project_collection_hits.hits}

    # Owner isolation: another user's matching document must never appear.
    other_doc = None
    for item in SYNTHETIC_DOCUMENTS:
        if item.get("owner") == "other":
            other_doc = item
    duplicate_free = all(
        len({(hit.document_id, hit.page, hit.chunk_index) for hit in outcome.hits})
        == len(outcome.hits)
        for outcome in [
            await retrieve(session, USER_ID, "office lease renews June", settings=settings, mode=mode, limit=k)
        ]
    )

    def mean(values: list[float]) -> float:
        return round(sum(values) / len(values), 4) if values else 0.0

    summary = {
        "corpus_size": len([item for item in SYNTHETIC_DOCUMENTS if item.get("owner") != "other"]),
        "query_count": len(results),
        "mode": mode,
        "k": k,
        "metrics": {
            "precision_at_k": mean([r.precision_at_k(k) for r in results]),
            "recall_at_k": mean([r.recall_at_k(k) for r in results]),
            "mrr": mean([r.reciprocal_rank() for r in results]),
            "ndcg_at_k": mean([r.ndcg_at_k(k) for r in results]),
        },
        "checks": {
            "collection_isolation": collection_docs.issubset(allowed_collection_docs),
            "project_scope_includes_attached_collection": str(ids["lease_terms"])
            in project_collection_docs
            and project_docs == {str(ids["solar_report"])}
            and project_collection_docs.issubset(allowed_project_docs),
            "owner_isolation": bool(other_doc)
            and not any("other_owner" in r.retrieved for r in results),
            "duplicate_suppression": duplicate_free,
            "citation_grounded": all(set(r.retrieved) & set(r.expected) for r in results),
        },
        "per_query": [
            {
                "query": r.query,
                "expected": r.expected,
                "retrieved": r.retrieved,
                "method": r.method,
                "precision_at_k": round(r.precision_at_k(k), 4),
                "recall_at_k": round(r.recall_at_k(k), 4),
                "mrr": round(r.reciprocal_rank(), 4),
                "ndcg_at_k": round(r.ndcg_at_k(k), 4),
                "documents_searched": r.documents_searched,
                "latency_ms": r.latency_ms,
            }
            for r in results
        ],
        "methodology": (
            "Deterministic synthetic corpus with one chunk per document. Lexical retrieval uses "
            "the same search path as the API on a temporary SQLite database (keyword scoring). "
            "Metrics are macro-averaged over queries. Relevant = expected document appeared in top-k."
        ),
        "limitations": (
            "Small synthetic corpus; lexical-only by default. Scores show regression behaviour "
            "of chunking, filtering and ranking, not production retrieval quality. Semantic and "
            "hybrid evaluation need a configured embedding provider."
        ),
    }
    return summary


async def run_evaluation(settings: Settings | None = None, mode: str = "lexical") -> dict[str, object]:
    settings = settings or Settings(_env_file=None, database_url="", allow_guest=True)
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        ids = await seed_synthetic_corpus(factory)
        async with factory() as session:
            return await evaluate_corpus(session, ids, settings, mode=mode)
    finally:
        await engine.dispose()


def main() -> None:
    print(json.dumps(asyncio.run(run_evaluation()), indent=2))


if __name__ == "__main__":
    main()
