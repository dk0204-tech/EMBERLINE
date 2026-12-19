# Emberline — Phase 12 Implementation Report

**Date:** 2026-12-19<br>
**Baseline:** `82a1c749382187e014ce631549a5cfbbd1124200` (Phase 11 candidate)<br>
**Local branch:** `phase-12-development`<br>
**Roadmap:** `docs/PHASE12_ROADMAP.md`

## 1. Scope selected: Knowledge Collections and Scoped Retrieval

Discovery found no existing Phase 12 specification. The backend already contained the
collections schema (`document_collections`, `collection_documents` from migration 002 with
owner RLS), service functions and authenticated routes under `/api/v1/collections`, but
the frontend had **zero** collections integration (no API client, no UI). That made a
complete, genuinely useful vertical slice immediately available without a new migration or
new paid dependency. Phase 12.1 wires that feature end-to-end and also fixes the verified
Phase 11 desktop layout defect caused by the global `.sidebar` class.

## 2. Architecture implemented

```text
LibraryWorkspace (collections panel)
  → phase11Api collections methods (Bearer user JWT)
  → FastAPI /api/v1/collections routes (user_required)
  → semantic_index collection services (owner-scoped queries)
  → PostgreSQL document_collections / collection_documents (existing migration 002 RLS)
```

Notes:

- Ownership comes only from the verified user token. Foreign collection IDs return 404
  `collection_not_found`; foreign document IDs reject the whole add request with 404
  `document_not_found`.
- Collection search returns only passages from documents in that collection and reports the
  actual retrieval method (`full_text` on PostgreSQL, `keyword` fallback on SQLite/tests,
  `no_match` when empty/without hits). It never claims hybrid retrieval when embeddings are
  absent.
- Deleting a collection removes membership rows only; documents, chunks and embeddings stay.

## 3. Files changed

Phase 12 frontend:

- `frontend/lib/phase11.ts` — added `DocumentCollection` interface.
- `frontend/lib/phase11-api.ts` — added `collections`, `createCollection`,
  `renameCollection`, `deleteCollection`, `addCollectionDocuments`,
  `removeCollectionDocuments`, `searchCollection` (encoded IDs, Bearer token, JSON body).
- `frontend/components/library/LibraryWorkspace.tsx` — Collections panel: create (name
  normalised, max 120), inline rename, delete with confirmation, add selected documents,
  remove one document from a collection, scoped search with loading/error/empty states and
  result cards (filename, page, chunk, score, retrieval method).
- `frontend/app/phase11.css` — `.ws-collection-list`, `.ws-collection`, `.ws-tag` styles.

Layout fix (Phase 11 defect found in review):

- `frontend/app/phase11.css` — `.ws-grid.sidebar` → `.ws-grid.split` (desktop and ≤980 px
  rules). The global chat `.sidebar` rule (264 px fixed width, border, background,
  backdrop-filter, `position: fixed` off-canvas at ≤860 px) was leaking into workspace
  grids.
- `frontend/components/workspace/HomeDashboard.tsx`, `AccountPanel.tsx`,
  `projects/ProjectDetailView.tsx`, `library/LibraryWorkspace.tsx`, `memory/MemoryWorkspace.tsx`,
  `prompts/PromptStudio.tsx`, `workflows/WorkflowStudio.tsx`, `forge/ForgeWorkspace.tsx`
  — `className="ws-grid sidebar"` → `className="ws-grid split"` (11 usages).
- Verified with a real authenticated browser: `.ws-grid.split` was 264 px wide before
  (grid columns 95 px / 152 px) and 1124 px after (columns 428 px / 680 px). New screenshots
  show normal cards. Other Phase 11 views that use the split layout share the fix.

Tests:

- `backend/tests/test_phase12_collections.py` — route integration test.
- `frontend/tests/phase12-collections.test.tsx` — UI/component tests (3).
- `frontend/tests/phase12-collections-api.test.ts` — API client contract tests (3).

Docs:

- `docs/PHASE12_ROADMAP.md`, `docs/PHASE12_IMPLEMENTATION_REPORT.md`,
  `docs/PHASE12_TEST_REPORT.md`, `docs/PHASE11_FINAL_STATUS.md`.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/screenshots/README.md` updated for collections
  and screenshots.

## 4. Database migrations added

**None.** Collections reuse `document_collections` and `collection_documents` from
`backend/migrations/002_create_collections.sql` (already applied to QA in the approved
Phase 11 run, never re-run here). Rollback guidance for this slice: revert the frontend
code; no schema or data rollback is needed because no table or row is added by Phase 12
code changes.

## 5. API endpoints implemented (frontend client for existing backend routes)

| Client method | HTTP | Path |
| --- | --- | --- |
| `collections` | GET | `/api/v1/collections` |
| `createCollection` | POST | `/api/v1/collections` |
| `renameCollection` | PATCH | `/api/v1/collections/{id}` |
| `deleteCollection` | DELETE | `/api/v1/collections/{id}` |
| `addCollectionDocuments` | POST | `/api/v1/collections/{id}/documents` |
| `removeCollectionDocuments` | DELETE | `/api/v1/collections/{id}/documents` |
| `searchCollection` | POST | `/api/v1/collections/{id}/search` |

## 6. Frontend features implemented

- Collections panel in Knowledge Library with count badge, create form, per-collection
  actions (Add selected, Rename, Search collection, Delete), member chips with remove
  buttons, empty states and inline messages.
- Scoped collection search panel with a query field, loading button and result list
  showing filename, page, content, chunk and score plus `searched_documents` and actual
  retrieval method.
- Existing document upload, whole-library search, document list and delete are unchanged.

## 7. QA verification (live QA project, synthetic data)

- Created a temporary collection with the disposable QA account, added an owned document,
  captured Knowledge Library screenshots, then deleted the collection (204).
- Live API probe (created and then deleted): document ingest 201 with 1 page/1 chunk,
  persistence confirmed, document search 200 with 1 hit (`full_text`), collection add 200,
  collection search 200 with 1 hit, collection delete 204, document kept, probe document
  deleted 204. No synthetic records were left behind.
- Workflow endpoint contract probe: create 201, start run 202 (`queued`), fetch 200
  (`running`), cleanup delete 204. No live paid provider output was produced or claimed.

## 8. Known limitations

- Semantic/hybrid collection search is supported by the backend but needs an embedding
  model configuration; local QA has none, so only lexical retrieval was exercised.
- Projects still attach individual documents; attaching a whole collection is a future
  milestone.
- The workflow run check is an API contract check, not a live provider integration test.
- Phase 12 changes are uncommitted on `phase-12-development`. No CI run exists for them
  because commit/push are not authorized. The Phase 11 CI evidence applies only to `82a1c74`.

## 9. Next milestone

Phase 12.2 candidates (in order): attach collections to projects and use collection scope
in chat retrieval; add collection-scoped semantic/hybrid verification when embedding
configuration exists; add collection ordering/bulk actions. Confirm priorities with the
owner before starting.
