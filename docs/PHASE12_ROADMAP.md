# Emberline Phase 12 Roadmap — Knowledge Intelligence, Project-Aware Chat and Source-Grounded AI

**Status date:** 2026-12-19<br>
**Release baseline:** `82a1c749382187e014ce631549a5cfbbd1124200` (Phase 11 candidate, now merged into main as `12c0082c5b1769248836f88617a63aec21992c08`)<br>
**Current branch HEAD:** `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae` (branch `phase-12-development`)<br>
**Status:** Committed and pushed; PR #2 open against main. CI passed 9/9 jobs. Vercel preview ready. Not merged or deployed.<br>
**Environment:** QA Supabase project `rencjjddyidjotnrwole` only; production untouched.

## 1. Product objective

Turn Emberline into a project-aware knowledge intelligence workspace. A user attaches
owned collections to projects, asks project-scoped questions, receives answers grounded in
retrieved chunks with inspectable citations, sees honest retrieval status, and can measure
retrieval quality with deterministic evaluation.

```text
User → Projects → Knowledge Collections → Documents → Pages/Chunks
     → Lexical + Semantic (optional) Retrieval → Project Context
     → Model Orchestration → Source-Grounded Answer → Citations + Evaluation
```

## 2. Scope delivered (Phase 12.1–12.10)

| Area | Delivered |
| --- | --- |
| 12.1 Collections | Existing collection CRUD, membership, scoped search preserved; indexing badges and retrieval mode control added. |
| 12.2 Project–collection | Additive `project_collections` junction (migration 006), attach/detach routes, project knowledge overview, Project Detail UI. |
| 12.3 Project-aware chat | `context_scope` (`auto`, `project`, `collection`, `global`) and `collection_id` enforced on the backend; explicit scope selector in chat; persisted conversation sources restored. |
| 12.4 Retrieval intelligence | Unified `retrieve()` abstraction: lexical (`full_text` / `keyword`), semantic with configured embeddings, hybrid RRF fusion, truthful fallback metadata. |
| 12.5 Source grounding | Numbered `[S#]` prompt markers, source panel with document, page, chunk, method, score, snippet and collection, clickable document/page links, unknown-marker notice. |
| 12.6 Ingestion lifecycle | `indexing_status` (`uploaded`, `processing`, `indexed`, `partially_indexed`, `failed`), error and indexed timestamp, status display, retry/reindex action. |
| 12.7 Context management | Scope selector plus attached-collection indicator; backend verifies ownership and project/collection membership. |
| 12.8 Evaluation | Deterministic synthetic corpus, Precision@k, Recall@k, MRR, nDCG@k, isolation, dedupe and citation checks, CLI runner. |
| 12.9 UX integration | Project knowledge panel, library indexing/search/retrieval status, source viewer deep links, responsive CSS at 1440×900, 768×1024, 390×844. |
| 12.10 Security | Token-derived ownership on every route, RLS migration 006, prompt-injection wrapper, citation allow-list, no secret logging. |

## 3. Out of scope

- Public sharing or collaboration across accounts.
- Destructive Phase 11 image migration or rerunning migrations 001–005.
- Starting model training or adding Phase 13 features.
- Paid provider calls for evaluation or verification.

## 4. Database plan

Migration `backend/migrations/006_phase12_knowledge_intelligence.sql` is additive:

- `project_collections (id, user_id, project_id, collection_id, created_at)` with foreign
  keys to `profiles`, `projects` and `document_collections` (`ON DELETE CASCADE`), unique
  `(project_id, collection_id)`, indexes on `(user_id, project_id)` and `collection_id`,
  RLS enabled and owner policy `project_collections_owner_all` requiring both the project
  and collection to belong to `auth.uid()`.
- `documents.indexing_status` default `'indexed'` with CHECK values, `indexing_error`,
  `indexed_at`.

Applied only to the dedicated QA database after verifying the QA project reference.
Rollback is the Down section (drops the new table, columns and constraint), with no
existing Phase 11 objects removed.

## 5. Acceptance criteria

1. Collections work on desktop and mobile; deleting a collection never deletes documents.
2. Projects list, attach and detach owned collections; detaching never deletes data.
3. Project chat retrieves only attached project collections/documents; global chat keeps
   explicit scope; collection scope stays inside that collection.
4. Missing embeddings report lexical/full-text and a fallback reason; semantic is never
   claimed without embeddings.
5. Answers cite only retrieved sources; unknown markers are flagged; sources open document
   pages owned by the user.
6. Creator identity remains exactly `I was created by Puneeth Ram.` for `dk_alpha`,
   `dk_beta`, `dk_gamma`, `dk_delta` with zero provider/search/document/embedding calls.
7. Backend and frontend local suites pass; QA live checks and three-size screenshots are
   captured; docs and reports are updated.
