# Third-party notices

## React Bits components

`frontend/components/ai/CrystalizedBall.tsx`, `DitherVeil.tsx`, `GlassSurface.tsx`, `NeonGlyphs.jsx` and `PlasmaWave.jsx` (with their CSS files) are taken from **React Bits** by DavidHDev and are used under the React Bits licence: the **MIT licence plus the Commons Clause**.

- Project: https://github.com/DavidHDev/react-bits
- CrystalizedBall: https://reactbits.dev/animations/crystalized-ball
- DitherVeil: https://reactbits.dev/animations/dither-veil
- GlassSurface: https://reactbits.dev/components/glass-surface
- NeonGlyphs: https://reactbits.dev/animations/neon-glyphs
- PlasmaWave: https://reactbits.dev/animations/plasma-wave

Copyright (c) DavidHDev and React Bits contributors.

The Commons Clause condition means you may not sell the components themselves, or a product whose value derives substantially from them, as a standalone offering. They are used here as parts of the Emberline application, not redistributed as a component library. If you fork this project for commercial use, review the current React Bits licence before you deploy.

The component source is preserved as supplied. Changes in this repository are limited to:

- exporting the preset table and type for the settings UI,
- importing the CSS from the same folder,
- warming the default palettes and passing reduced-motion, quality and pause props from the application.

`NeonGlyphs.jsx` and `PlasmaWave.jsx` are kept as JavaScript rather than rewritten in TypeScript, so the supplied shader sources stay byte-for-byte close to the originals. `allowJs` is enabled in `frontend/tsconfig.json` for these two files only in practice.

## Other libraries

| Package | Licence |
| --- | --- |
| Next.js, React, React DOM | MIT |
| Tailwind CSS | MIT |
| OGL | Unlicense / MIT |
| Lucide | ISC |
| react-markdown, remark-gfm | MIT |
| react-syntax-highlighter, Prism | MIT |
| Supabase JS and SSR helpers | MIT |
| FastAPI, Starlette, Pydantic, SQLAlchemy, HTTPX, Uvicorn | MIT / BSD-3-Clause as published |
| PyMuPDF | AGPL-3.0 (see note) |
| Pillow | MIT-CMU |
| pytesseract | MIT |
| Tesseract OCR | Apache-2.0 |
| python-docx | MIT |

### PyMuPDF licence note

PyMuPDF is distributed under the AGPL-3.0 (or a commercial licence from Artifex). This project uses it as a server-side dependency to read PDFs. If you distribute or host a modified version of this application, confirm that your use complies with the AGPL or obtain a commercial licence. If that is not acceptable, replace `app/services/ocr.py` PDF extraction with a permissively licensed PDF text library such as pypdf and keep OCR for scanned pages.

## Model and service terms

- Google Gemini API: Google API terms and generative AI additional terms.
- Groq: Groq terms of service.
- Hugging Face Inference Providers: Hugging Face terms of service and the terms of the underlying inference provider.
- Cloudflare Workers AI: Cloudflare terms and Workers AI data policy.
- Supabase: Supabase terms and acceptable use policy.

Provider data handling differs between free and paid tiers. The application discloses this in `/privacy`; verify the current terms for the account you deploy.
