# Emberline — Phase 12 Test Report

**Date:** 2026-12-19<br>
**Environment:** Windows, Git Bash; Node v26.13.1, npm 11.20, Next.js 16.5.1; Python backend virtualenv.<br>
**Baseline:** `82a1c749382187e014ce631549a5cfbbd1124200` (now merged into main); branch HEAD `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae` on `phase-12-development`.<br>
**QA project:** `rencjjddyidjotnrwole` (local QA only; production untouched).

## Summary

| Check | Result | Evidence |
| --- | --- | --- |
| Backend full suite | **PASS** | `python -m pytest -o addopts="" -q` → 721 passed, 31 skipped, 1 warning (45.11 s) |
| Phase 12 targeted backend tests | **PASS** | `pytest -o addopts="" -q tests/test_phase12_*.py tests/test_conversations.py` → 37 passed (32 Phase 12 + 5 conversation tests) |
| Creator identity regression | **PASS** | Exact `I was created by Puneeth Ram.` for `dk_alpha`, `dk_beta`, `dk_gamma`, `dk_delta`; zero provider/search/document/embedding/quota calls asserted |
| Retrieval evaluation | **PASS** | CLI `python -m app.services.retrieval_evaluation` → Precision@3 0.90, Recall@3 1.00, MRR 1.00, nDCG@3 1.00; isolation/dedupe/citation checks true; 2–7 ms/query |
| Frontend lint | **PASS** | `npm run lint` exit 0; 0 errors, 8 pre-existing warnings in `tests/phase11_3.test.tsx` |
| Frontend typecheck | **PASS** | `npm run typecheck` exit 0 |
| Frontend tests | **PASS** | `npm test` → 21 files, 204 tests passed (includes 3 new Phase 12 test files) |
| Frontend production build | **PASS** | `npm run build` exit 0, all routes compiled |
| Migration 006 on QA | **PASS** | Applied 11 additive statements; verified `project_collections`, `documents` columns `indexing_status/indexing_error/indexed_at`, RLS enabled, 1 owner policy |
| Live QA project knowledge/collection API | **PASS** | Created synthetic QA project/collection, attached document, overview returned collections=1, docs=2, indexed=1, awaiting=1, lexical retrieval available |
| Live QA retrieval + fallback | **PASS** | Lexical collection search 200, `full_text`, 1 hit, metadata `documents_searched=2`, `selected_chunks=1`, `scope=collection`, cold `duration_ms=2373`; hybrid request returned 200 `full_text` with `fallback_reason=embedding_not_configured` |
| Live QA source viewer | **PASS** | `GET /documents/{id}/pages` 200 with 1 page; browser source viewer opened with document/page text |
| Live QA persisted citation UI | **PASS (seeded data)** | Seeded QA conversation message attachments (`document_source`) rendered numbered source panel, page link and metadata after fixing conversation detail loading; no live paid chat call |
| Browser screenshots | **PASS** | 12 new screenshots at 1440×900, 768×1024, 390×844 in `docs/screenshots/phase12/` |
| Backend `pytest -q` as-is | **PASS** | exit 0 (no summary printed by configured `-q`; summary above from `-o addopts="" -q`) |
| PostgreSQL integration suites | **PASS** | `tests/test_postgres_phase12.py` → 2 passed; `test_postgres_jsonb.py` → 6 passed; `test_postgres_audio.py` → 6 passed; `test_postgres_phase11.py` → 4 passed; `test_postgres_web_search_accounting.py` → 10 passed; all on disposable local PG 16.16 at 127.0.0.1:55433 (no production contact) |
| Semantic/hybrid live with real embeddings | **NOT TESTED** | No embedding model/provider configured in local QA; paths tested with deterministic fake embedding service |
| Remote CI for Phase 12 | **PASS** | Push run `50469262583` (9/9 jobs) and PR run `50470432400` (9/9 jobs) on branch `phase-12-development` |
| Production deployment | **NOT DONE** | Not authorized; Vercel preview ready, production unchanged |
| Email login/delivery | **BLOCKED** | Phase 11 SMTP `.test` domain blocker unchanged; unrelated to Phase 12 |

## New automated tests

### Backend

- `tests/test_phase12_project_knowledge.py` — project-collection attach/detach, duplicate-safe
  attach, cross-owner 404, project knowledge overview counts/availability, missing collection
  handling.
- `tests/test_phase12_retrieval.py` — lexical/semantic fallback truthfulness, hybrid RRF
  method, scope enforcement (owner/collection/global), top-k/min-score/dedupe,
  `/documents/{id}/pages`, `/documents/{id}/reindex` (503 without embeddings, foreign 404),
  numbered untrusted prompt context and indexing status fields.
- `tests/test_phase12_evaluation.py` — Precision@k, Recall@k, MRR, nDCG@k, synthetic corpus,
  collection/project/owner isolation, duplicate suppression, citation grounding.
- `tests/test_phase12_identity_regression.py` — all four aliases and creator/provenance
  questions return exact creator answer for creator questions; asserts zero provider,
  search, document, embedding and quota calls.
- `tests/test_conversations.py` — added persisted message/source attachment detail test;
  fixed test storage stub so conversation detail can be tested in isolation.
- `tests/test_postgres_phase12.py` — Phase 12 PostgreSQL integration tests: migration 006
  schema/FK/unique/index/RLS audit, idempotency, Down/Up recovery, two-user RLS
  attach/detach/cascade/cross-owner denial, no-user-set denial.

### Frontend

- `tests/phase12-project-knowledge.test.tsx` — knowledge overview, multi-select attach,
  detach-keeps-collection behavior, success messages.
- `tests/phase12-chat-context.test.tsx` — request sends `context_scope=collection`,
  `collection_id`, `project_id`; SSE `sources` event carries chunk metadata/retrieval;
  citation panel renders numbered source, page link, snippet, collection, unknown `[S9]`
  warning.
- `tests/phase12-knowledge-api.test.ts` — encoded attach/detach URLs, project knowledge,
  document pages, reindex, and collection search mode payloads.

## QA synthetic data notes

- QA collection `Phase 12 QA knowledge` contains the existing QA document
  `RLS-Test-Document-A.txt` (0 chunks, awaiting indexing) and uploaded synthetic
  `phase12-knowledge-demo.txt` (1 chunk, indexed). The synthetic project
  `Phase 12 Knowledge Demo` has that collection attached.
- A QA conversation (`Project knowledge: lease renewal`) with persisted
  `document_source` attachments was seeded to verify conversation detail and citation
  rendering without a paid model call. These synthetic QA fixtures remain in the QA
  database for screenshot reproducibility; production is unchanged.
- QA credentials remain only in git-ignored `backend/.qa-test-credentials.json`; no
  passwords, tokens or auth URLs are recorded in docs or screenshots.

## Limits

- Evaluation metrics are synthetic regression metrics on a 6-document corpus using the
  SQLite keyword path; they are not production quality claims.
- Only migration 006 was applied, only to QA. No Phase 11 migration was rerun.
- Remote CI verified: push run `50469262583` (9/9 jobs) and PR run `50470432400` (9/9 jobs).
- Vercel preview is ready. Production deployment not performed.
