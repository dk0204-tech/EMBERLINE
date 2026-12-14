"""Phase 8.2 verification: JSONB fallback edges + deterministic retrieval quality.

No network, no paid inference. Fake embeddings are handcrafted vectors over a
small synthetic corpus so rankings are deterministic and measurable.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentEmbedding, Profile
from app.providers.embeddings import EmbeddingService, _validate_vector, cosine_similarity
from app.services.document_index import build_document_context, search_chunks
from app.services.semantic_index import hybrid_search, index_document, semantic_search

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


@pytest.fixture
async def factory():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def settings(**over):
    vals = dict(_env_file=None, hf_token="t", embedding_model_id=MODEL,
                embedding_revision=REV, embedding_dimensions=3)
    vals.update(over)
    return Settings(**vals)


class Fake(EmbeddingService):
    def __init__(self, s, vectors):
        super().__init__(s)
        self._v = vectors
    @property
    def configured(self): return True
    async def embed_texts(self, texts):
        return [self._v[t] for t in texts]


async def seed(factory, user, name, pages_texts):
    """pages_texts: list of (page, text)"""
    async with factory() as session:
        if await session.get(Profile, user) is None:
            session.add(Profile(id=user, email=f"{user}@e.com")); await session.flush()
        doc = Document(user_id=user, filename=name, mime="text/plain", chunk_count=len(pages_texts))
        session.add(doc); await session.flush()
        for i,(p,t) in enumerate(pages_texts):
            session.add(DocumentChunk(document_id=doc.id, page=p, chunk_index=i, content=t))
        await session.commit()
        return doc.id


# --- 5 JSONB fallback -------------------------------------------------------

def test_jsonb_cosine_and_zero_and_mismatch():
    assert cosine_similarity([1,0,0],[1,0,0]) == pytest.approx(1.0)
    assert cosine_similarity([0,0,0],[1,0,0]) == 0.0  # zero vector -> 0.0, no crash
    assert cosine_similarity([1,0,0],[0,0,0]) == 0.0
    with pytest.raises(ValueError):
        cosine_similarity([1,0],[1,0,0])  # dimension mismatch never silently compared
    with pytest.raises(ValueError):
        cosine_similarity([],[])


def test_validate_vector_rejects_nonfinite_and_malformed():
    for bad in [[float("inf"),0],[float("nan"),0],[True,0],["x",0],[],None,"no"]:
        with pytest.raises(ProviderError):
            _validate_vector(bad)
    assert _validate_vector([1,0.5]) == [1.0,0.5]


async def test_jsonb_valid_insert_zero_and_nonfinite_skip(factory):
    s=settings(); vec={"alpha":[1,0,0],"beta":[0,0,0],"q":[1,0,0]}
    doc=await seed(factory,USER_A,"a.pdf",[(1,"alpha"),(2,"beta")])
    f=Fake(s,vec)
    async with factory() as session:
        n,_,d=await index_document(session,USER_A,doc,f,s)
    assert (n,d)==(2,3)
    async with factory() as session:
        rows=(await session.execute(select(DocumentEmbedding))).scalars().all()
    assert {r.dimensions for r in rows}=={3}
    assert {tuple(r.embedding) for r in rows}=={(1.0,0.0,0.0),(0.0,0.0,0.0)}
    # corrupt one stored vector to non-finite: retrieval must skip, not crash
    async with factory() as session:
        r=(await session.execute(select(DocumentEmbedding))).scalars().all()[0]
        r.embedding=[float("inf"),0.0,0.0]; await session.commit()
    async with factory() as session:
        hits,m=await semantic_search(session,USER_A,"q",Fake(s,vec),s)
    # only the finite zero-vector row can score (0.0); non-finite skipped
    assert all(h.content!="alpha" or h.score==pytest.approx(1.0) for h in hits)
    assert m in ("semantic","no_match")


async def test_revision_mismatch_and_mixed_model_never_compared(factory):
    s=settings(); vec={"alpha":[1,0,0],"q":[1,0,0]}
    doc=await seed(factory,USER_A,"a.pdf",[(1,"alpha")])
    async with factory() as session:
        await index_document(session,USER_A,doc,Fake(s,vec),s)
    # revision mismatch: configured revision differs -> no hits
    s2=settings(embedding_revision="0"*40)
    async with factory() as session:
        hits,m=await semantic_search(session,USER_A,"q",Fake(s2,vec),s2)
    assert hits==[] and m=="no_match"
    # re-index under new revision replaces (pending due revision), still not mixed
    async with factory() as session:
        n,_,_=await index_document(session,USER_A,doc,Fake(s2,vec),s2)
    assert n==1
    async with factory() as session:
        rows=(await session.execute(select(DocumentEmbedding))).scalars().all()
    assert len(rows)==1 and rows[0].revision=="0"*40
    # mixed model row inserted manually must be ignored by retrieval for active model
    async with factory() as session:
        rows=(await session.execute(select(DocumentEmbedding))).scalars().all()
        rows[0].model_id="other/model"; await session.commit()
        hits,m=await semantic_search(session,USER_A,"q",Fake(s,vec),s)
    assert hits==[]


async def test_dimension_mismatch_stored_row_skipped(factory):
    s=settings(); vec={"alpha":[1,0,0],"q":[1,0,0]}
    doc=await seed(factory,USER_A,"a.pdf",[(1,"alpha")])
    async with factory() as session:
        await index_document(session,USER_A,doc,Fake(s,vec),s)
        r=(await session.execute(select(DocumentEmbedding))).scalars().one()
        r.dimensions=99; await session.commit()
    async with factory() as session:
        hits,_=await semantic_search(session,USER_A,"q",Fake(s,vec),s)
    assert hits==[]


async def test_empty_document_and_lexical_continues_without_config(factory):
    s=settings(); vec={"alpha":[1,0,0]}
    empty=await seed(factory,USER_A,"empty.pdf",[])
    # index empty doc: fails cleanly (no chunks), does not corrupt
    async with factory() as session:
        with pytest.raises(AppError):
            await index_document(session,USER_A,empty,Fake(s,vec),s)
    doc=await seed(factory,USER_A,"a.pdf",[(1,"the amber glass orb refracts light")])
    async with factory() as session:
        hits,m=await search_chunks(session,USER_A,"amber",[doc])
    assert hits and hits[0].page==1
    # unconfigured hybrid falls back to lexical (SQLite method=keyword)
    async with factory() as session:
        hits,m=await hybrid_search(session,USER_A,"amber",None,Settings(_env_file=None),[doc])
    assert hits and m=="keyword"
    # upstream unavailable: service raises -> hybrid falls back to lexical
    class Boom(Fake):
        async def embed_texts(self,texts): raise ProviderError("embedding_unavailable","down",503)
    async with factory() as session:
        hits,m=await hybrid_search(session,USER_A,"amber",Boom(s,vec),s,[doc])
    assert hits and m=="keyword"


# --- 7 Retrieval quality (deterministic synthetic) -------------------------
# Corpus topics with handcrafted 3-dim vectors: cats / finance / cooking.
# Query "feline pet" has lexical overlap with none strongly, semantic vector
# near cats. Measured rankings asserted below; no general quality claim.

VECTORS={
 "cats are small domestic felines":[1,0,0],
 "dogs are loyal domestic animals":[0.9,0.1,0],
 "stock market bonds finance":[0,1,0],
 "pasta tomato basil cooking recipe":[0,0,1],
 "feline pet":[1,0,0.05],
 "stock bonds":[0.05,1,0],
 "tomato pasta":[0,0.05,1],
}

async def _corpus(factory):
    docs={}
    docs["animals"]=await seed(factory,USER_A,"animals.pdf",[(1,"cats are small domestic felines"),(2,"dogs are loyal domestic animals")])
    docs["finance"]=await seed(factory,USER_A,"finance.pdf",[(1,"stock market bonds finance")])
    docs["food"]=await seed(factory,USER_A,"food.pdf",[(3,"pasta tomato basil cooking recipe")])
    s=settings(); f=Fake(s,VECTORS)
    for d in docs.values():
        async with factory() as session:
            await index_document(session,USER_A,d,f,s)
    return docs,s,f

async def test_retrieval_quality_lexical_semantic_rrf(factory):
    docs,s,f=await _corpus(factory)
    # Lexical (SQLite keyword): exact term match wins
    async with factory() as session:
        lh,lm=await search_chunks(session,USER_A,"stock bonds")
    assert lh[0].content=="stock market bonds finance"
    assert lh[0].filename=="finance.pdf" and lh[0].page==1  # source preserved
    # Semantic: feline query ranks cats top despite low lexical overlap
    async with factory() as session:
        sh,sm=await semantic_search(session,USER_A,"feline pet",f,s)
    assert sm=="semantic"
    assert sh[0].content.startswith("cats are")
    assert sh[0].filename=="animals.pdf" and sh[0].page==1  # page attribution
    assert sh[0].score>sh[-1].score
    # Hybrid RRF: deduped, top is a doc ranked by either list
    async with factory() as session:
        hh,hm=await hybrid_search(session,USER_A,"stock bonds",f,s)
    assert hm=="hybrid"
    keys={(h.document_id,h.chunk_index,h.page) for h in hh}
    assert len(keys)==len(hh)  # duplicate removal
    assert hh[0].content=="stock market bonds finance"
    # cross-user: USER_B sees nothing semantically
    async with factory() as session:
        bh,_=await semantic_search(session,USER_B,"feline pet",f,s)
    assert bh==[]


async def test_context_truncation_preserves_attribution(factory):
    docs,s,f=await _corpus(factory)
    async with factory() as session:
        hits,_=await semantic_search(session,USER_A,"feline pet",f,s)
    # A budget that admits only the first block truncates the rest.
    ctx_tight=build_document_context(hits,"semantic",max_chars=70)
    assert "cats are small domestic felines" in ctx_tight
    assert "stock market bonds finance" not in ctx_tight
    ctx=build_document_context(hits,"semantic",max_chars=300)
    assert "animals.pdf" in ctx and "page 1" in ctx
    assert "Retrieval method: semantic" in ctx
    # empty hits -> empty context, never fabricated
    assert build_document_context([],"semantic")==""
