# Emberline — Phase 12 Test Report

**Date:** 2026-12-19<br>
**Environment:** Windows, Git Bash; Node v26.13.1, npm 11.20, Next.js 16.5.1; Python backend virtualenv.<br>
**Baseline commit:** `82a1c749382187e014ce631549a5cfbbd1124200` (plus uncommitted Phase 11/12 local changes on `phase-12-development`).

## Summary

| Check | Result | Evidence |
| --- | --- | --- |
| Backend targeted Phase 12 test | **PASS** | `pytest tests/test_phase12_collections.py` → 1 passed |
| Backend full regression | **PASS** | `pytest -o addopts="" -q` → 689 passed, 29 skipped, 1 warning (53 s) |
| Frontend lint | **PASS** | `npm run lint` exit 0, 0 errors, 8 pre-existing warnings (`_input`/`_init` in `tests/phase11_3.test.tsx`) |
| Frontend typecheck | **PASS** | `npm run typecheck` exit 0 |
| Frontend tests | **PASS** | `npx vitest run` → 18 files, 197 tests passed |
| Frontend production build | **PASS** | `npm run build` exit 0, all routes compiled |
| Live QA authenticated sign-in | **PASS** | Browser token request 200, `apikey` length 208 (`eyJ…`), session persisted after reload |
| Live QA Library ingest/search | **PASS** | ingest 201 (1 page, 1 chunk, persisted); document search 200 (1 hit, `full_text`); listed |
| Live QA collection API | **PASS** | create 200, add 200, search 200 (1 hit, `full_text`, 1 doc), delete 204, document kept |
| Live QA workflow run contract | **PASS (contract only)** | workflow create 201, run start 202 (`queued`), fetch 200 (`running`), delete 204 |
| Browser layout measurement | **PASS** | `.ws-grid.split` 1124 px wide after fix (columns 428/680); before fix 264 px (95/152) |
| GitHub Actions on release SHA | **PASS** | Runs 50289707248 (push) and 50289712861 (pull_request): 8/8 jobs success on `82a1c749382187e014ce631549a5cfbbd1124200` |
| Email authentication (live delivery) | **BLOCKED** | No owner inbox/SMTP; Supabase rejects `.test` domains |
| Live provider workflow execution | **NOT TESTED** | No provider key / paid authorization; contract verified only |
| Phase 12 CI | **NOT TESTED** | Changes are local and uncommitted; push not authorized |
| Production deployment | **NOT TESTED** | No deployment access or authorization |

## New automated tests

### Backend — `backend/tests/test_phase12_collections.py`

Uses the real FastAPI app with an in-memory SQLite database and auth dependency overrides.
Asserts: name normalisation, list, rename, add owned document, reject foreign document with
404 `document_not_found` and no membership written, scoped lexical search returns only the
owned document, User B gets an empty list and 404 on rename/add/search/delete of User A's
collection, removing the document empties the collection and search returns zero
`searched_documents`/no hits, deleting a collection returns 204 and keeps the document.

### Frontend — `frontend/tests/phase12-collections.test.tsx`

1. Empty collections state and create action (asserts API call and rendered result).
2. Select a document → add to collection → open scoped search → submit → asserts
   `searchCollection(id, token, query)` and rendered passage plus method/count.
3. Rename via inline form, remove document from collection, delete collection with
   confirmation and removal from the UI.

### Frontend — `frontend/tests/phase12-collections-api.test.ts`

Asserts URL paths (including `encodeURIComponent` for IDs), methods (GET/POST/PATCH/DELETE),
Bearer header, JSON content type and bodies for create, scoped search, add/remove documents
and delete.

## Notes and limits

- The backend full run was executed without PostgreSQL test environment variables, so
  PostgreSQL-only suites were skipped in this pass (29 skipped, including host Tesseract and
  pgvector). The same suites passed in the earlier Phase 11 run (714 passed, 3 skipped on
  PostgreSQL 16.16) and in remote CI on `82a1c74` (postgres-jsonb, postgres-audio,
  postgres-phase11, postgres-web-search-accounting jobs).
- No provider, Tavily, embedding or paid call was made during these tests.
- No secrets, tokens or passwords are included in this report or in screenshots.
- Temporary QA probe data was deleted. Screenshots are under
  `docs/screenshots/phase11-2/` (sign-in, dashboard, workspace × 1440×900, 768×1024, 390×844)
  and `docs/screenshots/phase12/` (library collections × same three sizes).
