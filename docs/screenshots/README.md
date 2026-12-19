# Screenshots

Captured from the local development build at 1440×900 and 390×844, with no AI provider keys configured. The provider banners therefore show the real "not configured" state instead of a fake success state.

| File | View |
| --- | --- |
| `landing.png` | Landing hero and Ember core |
| `chat.png` | Workspace empty state and GlassSurface composer |
| `documents.png` | Document reader with a real extracted TXT result |
| `images-veil.png` | DitherVeil preview over a real image |
| `images.png` | Image Studio empty and not-configured state |
| `settings.png` | Settings, presets, providers |
| `settings-light.png` | Light appearance |
| `mobile-chat.png` | Mobile workspace at 390×844 |

The yellow/blue "Freebuff" badge and the Next.js dev indicator are browser/dev overlays, not part of the application.

## Authenticated QA captures

`phase11-2/` contains real authenticated captures from the QA Supabase project at
1440×900, 768×1024 and 390×844: `signin-*`, `dashboard-*`, `workspace-*`. The dashboard
was recaptured after the `.ws-grid.split` layout fix.

`phase12/` contains the Phase 12 captures at 1440×900, 768×1024 and 390×844:

- `library-collections-*` — Phase 12.1 Knowledge Collections panel with a temporary QA collection.
- `project-knowledge-*` — Project Detail with attached collection, knowledge overview counts and attach/detach controls.
- `library-search-*` — Knowledge Library with indexed/awaiting badges, collection membership, retrieval mode and scoped collection search hit with method/score metadata.
- `source-viewer-*` — Owner-only document page viewer opened from the library/source link.
- `project-chat-citations-*` — Project chat with the explicit scope control, attached-collection indicator and numbered source panel (document, page, chunk, method, score, snippet, collection).

The Phase 12 screenshots were captured with a local production build against the local
backend on the QA database, using the synthetic QA project/collection and synthetic
knowledge note. The chat citation view uses a seeded QA conversation with persisted
`document_source` attachments; no paid model call was made. No passwords, tokens or
private account information are shown.
