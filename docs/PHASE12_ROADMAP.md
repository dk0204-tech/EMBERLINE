# Emberline Phase 12 Roadmap — Knowledge Collections and Scoped Retrieval

**Status date:** 2026-12-19<br>
**Release candidate baseline:** `82a1c749382187e014ce631549a5cfbbd1124200`<br>
**Local development branch:** `phase-12-development` (uncommitted changes only; no push)<br>
**Owner:** Puneeth Ram / authorized release operator.

## 1. Phase 12 objective

Turn the existing per-document Knowledge Library into a **collections-first library**.
Users group their own documents into named collections and run retrieval scoped to one
collection. This is delivered as a complete vertical slice: PostgreSQL schema and RLS
(already present from migration 002), FastAPI routes, frontend integration and UI, and tests.

## 2. Problem being solved

The Knowledge Library lets a user select individual documents before a search, but it has no
persistent way to save a reusable group of documents. The backend already stores
`document_collections` and `collection_documents` with owner-scoped RLS and exposes
`/api/v1/collections` CRUD plus scoped search. The frontend has **no collections UI or API
client**, so users cannot create, reuse or search a collection. This is unfinished,
user-visible Phase 8/11 scope that fits naturally at the start of Phase 12.

## 3. User-facing value

- Save a named group such as "Contract review" once and reuse it.
- Add or remove owned documents without copying or duplicating them.
- Search only the documents inside a collection, with page-cited passages and the actual
  retrieval method shown (`full_text`, `keyword`, `hybrid` or `no_match`).
- Delete a collection without deleting documents.
- Rename a collection without touching its members.
- One account can never see, change, search or delete another account's collections.

## 4. Feature boundaries

In scope for Phase 12.1:

- Collections panel in the Knowledge Library: create, list, rename, delete.
- Add currently selected documents to a collection; remove one document from a collection.
- Scoped lexically-ranked search inside a collection.
- API client methods in `frontend/lib/phase11-api.ts` for every collections endpoint.
- Typed `DocumentCollection` model and frontend unit/UI tests.
- Backend route integration test for CRUD, ownership isolation, scoped search and safe delete.

Out of scope for this slice (later milestones):

- Embedding or vector indexing changes; semantic/hybrid collection search reuses the
  existing embedding service and is already supported by the backend `mode` field.
- Attaching collections to projects or chat context. Projects keep attaching individual
  documents in this slice.
- Sharing collections across users, public links, or cross-account collaboration.
- Bulk upload, folder sync, or re-ordering of documents in a collection.

## 5. Architecture

```text
Knowledge Library UI (frontend/components/library/LibraryWorkspace.tsx)
   │  phase11Api.collections / createCollection / renameCollection / deleteCollection
   │  phase11Api.addCollectionDocuments / removeCollectionDocuments / searchCollection
   ▼
FastAPI routes (backend/app/api/routes/documents.py)
   │  /api/v1/collections...
   │  Depends(user_required) → owner ID comes only from the verified Supabase JWT
   ▼
Services (backend/app/services/semantic_index.py)
   │  create/list/rename/delete collection
   │  add/remove owned documents, reject foreign document IDs with 404
   │  search_collection → lexical full-text/keyword fallback, optional semantic/hybrid
   ▼
PostgreSQL: document_collections, collection_documents (migration 002, RLS owner policies)
Documents and chunks: documents, document_chunks (migration 001)
```

## 6. Backend changes

Reused existing, already-tested routes and services; no endpoint contract change:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/collections` | List the owner's collections with member document IDs |
| `POST` | `/api/v1/collections` | Create a collection (`{name}`) |
| `PATCH` | `/api/v1/collections/{id}` | Rename a collection |
| `DELETE` | `/api/v1/collections/{id}` | Delete a collection (keeps documents) |
| `POST` | `/api/v1/collections/{id}/documents` | Add owned documents (`{document_ids}`) |
| `DELETE` | `/api/v1/collections/{id}/documents` | Remove documents (`{document_ids}`) |
| `POST` | `/api/v1/collections/{id}/search` | Scoped search (`{query, mode}`) |

Added: `backend/tests/test_phase12_collections.py` covering the route contract and
ownership isolation over the FastAPI app.

## 7. Frontend changes

- `frontend/lib/phase11.ts`: new `DocumentCollection` interface.
- `frontend/lib/phase11-api.ts`: seven collections methods using the existing
  `apiRequest` Bearer-token boundary.
- `frontend/components/library/LibraryWorkspace.tsx`: Collections panel with create,
  inline rename, delete with confirmation, add selected documents, per-document removal,
  scoped search with loading/error/empty states and a clear statement that documents are
  never deleted with a collection.
- `frontend/app/phase11.css`: `.ws-collection-list`, `.ws-collection`, `.ws-tag` styles
  that reuse existing Emberline colour and spacing variables.
- Renamed the workspace split-layout modifier from `ws-grid sidebar` to `ws-grid split` in
  11 Phase 11 views so the global chat `.sidebar` rule (fixed 264 px width, border and
  mobile off-canvas behaviour) no longer leaks into workspace cards. This fixes the narrow
  dashboard cards reported at 1440×900.

## 8. Database changes

**No new migration is needed.** Both tables and their owner-scoped RLS policies already
exist in `backend/migrations/002_create_collections.sql`:

- `document_collections (id, user_id → profiles, name, created_at, updated_at)` with an
  index on `(user_id, updated_at)` and RLS owner policy.
- `collection_documents (collection_id, document_id, created_at)` with cascade on both
  foreign keys and RLS policies that require the parent collection to belong to the user.
- The QA project `emberline-phase11-qa` already has these tables from the approved
  migration run (migrations 0001–005). Do not rerun migrations.

## 9. API contracts

- Auth: `Authorization: Bearer <user access token>` on every collections route. Ownership
  comes from the verified token, never from the request body.
- Collection summary: `{ "id": string, "name": string, "document_ids": string[] }`.
- Add documents: only documents owned by the caller are accepted; any foreign or missing ID
  rejects the whole request with `404 document_not_found`.
- Collection search: `{ "query": string (2–1000 chars), "mode": "lexical"|"semantic"|"hybrid" }`
  returns `{ hits, searched_documents, retrieval }`. Unknown/missing collection returns
  `404 collection_not_found`. Empty collection returns `hits: []`, `searched_documents: 0`,
  `retrieval: "no_match"`.
- Delete: `204 No Content`. Document rows are never removed by collection deletion.

## 10. Security and RLS implications

- Every route depends on `user_required`; the user ID comes only from the verified token.
- Every service query filters by `user_id`; foreign collection IDs return 404 (existence is
  not revealed).
- Foreign document IDs are rejected before membership rows are written.
- RLS remains the second layer for direct database access; migration 002 policies already
  scope both tables to the owning user.
- No secrets are added to frontend code or to `NEXT_PUBLIC_*` variables.
- The creator identity answer (`I was created by Puneeth Ram.`) and provider abstraction
  are untouched.

## 11. Provider requirements

None. Collections are metadata and retrieval over documents the user already uploaded.
No paid provider, embedding or Tavily call is added. Deterministic mock/lexical retrieval is
used in tests; real semantic search still requires the existing embedding configuration.

## 12. Testing strategy

- Backend: route integration test with in-memory SQLite covering create, normalised name,
  list, rename, add/remove, scoped lexical search hit, cross-user 404 isolation on every
  mutating and read route, empty-collection search and delete-keeps-document.
- Existing backend suites continue to cover the underlying collection service and SQLite
  and PostgreSQL migration 002 RLS.
- Frontend: component tests for empty state + create, add selected + scoped search with
  results, rename + remove + delete with confirmation; API client tests for URLs, HTTP
  methods, Bearer token, JSON bodies and encoded IDs.
- Full frontend lint, typecheck, unit tests and production build; full backend pytest.

## 13. Acceptance criteria

1. A signed-in user can create, rename and delete a collection from `/library`.
2. Selected owned documents can be added to a collection and removed from it; the document
   remains in the library in both cases.
3. Searching a collection returns only passages from documents in that collection and
   shows the actual retrieval method.
4. Another user receives 404 on every collection read/write route and sees an empty list.
5. A foreign document ID is rejected and no membership row is written.
6. Deleting a collection keeps all documents.
7. `npm run lint`, `npm run typecheck`, `npm test` and `npm run build` pass; backend
   `pytest` passes; the new tests pass.
8. Dashboard workspace cards render at normal desktop width after the CSS class fix.

## 14. Deployment requirements

- No new migration to apply. Confirm QA/production Supabase has migrations 001–004 (which
  include `002_create_collections.sql`) before using collections in an environment.
- Deploy normally through the existing Vercel/Render pipeline only after explicit
  authorization. No frontend or backend environment variable changes are required.
- Local screenshots must be retaken after the CSS fix before release sign-off.

## 15. Risks and rollback

| Risk | Mitigation |
| --- | --- |
| CSS class rename (`.ws-grid.sidebar` → `.ws-grid.split`) missed a reference | All 11 component usages and two CSS rules were updated; responsive rules still collapse `.split` to one column at ≤980 px. Verified by layout measurement and screenshots. |
| Collection search returns no hits when embeddings are not configured | The UI labels the library as lexical plus optional semantic and reports the actual `retrieval` method; `/api/v1/collections/{id}/search` defaults to lexical. |
| DELETE with a JSON body is rejected by an unusual proxy | Same-origin through the existing backend; FastAPI accepts it and the route test covers it. |
| Rollback | Revert the Phase 12 frontend changes only; backend routes and tables existed before Phase 12, so no data rollback is needed. Existing documents are never deleted by collections. |
