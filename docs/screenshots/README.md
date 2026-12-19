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

`phase12/` contains `library-collections-*` at the same three sizes showing the
Knowledge Collections panel with a temporary QA collection (removed after capture).
No passwords, tokens or personal data are shown.
