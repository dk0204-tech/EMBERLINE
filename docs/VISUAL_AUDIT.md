# Visual component audit

This audit covers the three components named in the brief. It records what is present in this repository and what was actually checked in a browser. No original Solvane media or reference files are present in the workspace, so no source-fidelity claim is made beyond the vendored React Bits components.

## CrystalizedBall

File: `frontend/components/ai/CrystalizedBall.tsx`. Presets: `frontend/lib/presets.ts`.

| Preset | Present | Selectable | Original config preserved |
| --- | --- | --- | --- |
| Plasma | yes | Settings, landing default options | yes |
| Aurora | yes | Settings | yes |
| Nebula | yes | Settings | yes |
| Ember | yes (default) | Settings, landing hero | yes |
| Frost | yes | Settings | yes |
| Solar | yes | Settings | yes |
| Eclipse | yes | Settings | yes |
| Abyss | yes | Settings | yes |

| Behaviour | Status | Evidence |
| --- | --- | --- |
| WebGL render with fallback | present | `ball-fallback` layer; landing and settings render the orb |
| Pointer interaction | present | `interactive`, `hoverStrength`; hero uses both |
| Intro and pause | present | `intro`, `paused={reducedMotion}` |
| Quality budgets | present | `particleCount` from `useSettings` quality and viewport |
| Context-loss / unmount cleanup | present | render loop and context release in component |
| Mobile rendering | checked | landing and settings at 390×844 and 375×812 |
| Reduced motion | present | settings toggle and system preference |

The live checks confirmed the eight preset buttons exist in Settings and the orb renders. They did not measure frame rate.

## DitherVeil

File: `frontend/components/ai/DitherVeil.tsx`. Controls: `frontend/components/image-studio/ImageStudio.tsx`.

| Algorithm | Present | Functional | Accessible in UI | Config preserved |
| --- | --- | --- | --- | --- |
| Bayer (ordered) | yes | yes | Pattern selector (`bayer`) | yes |
| Noise (blue noise texture) | yes | yes | Pattern selector (`noise`) | yes |
| Atkinson | yes | yes | Pattern selector (`atkinson`) | yes — 8-row error matrix |
| Floyd–Steinberg | yes | yes | Pattern selector (`floyd`, default) | yes — 8-row error matrix |
| Line-based engraving | yes | yes | Pattern selector (`lines`) | yes |
| Duotone palette | yes | yes | Palette selector (default) | ink, paper, rim colours |
| RGB palette | yes | yes | Palette selector (`rgb`) | per-channel displacement |

Other exposed controls: pixel size (grain), reveal radius, contrast, levels, softness, rim and click burst. The reveal is pointer and touch driven. The Image Studio stage uses DitherVeil until the user selects **Original view**, and download gets the undithered stored image.

## GlassSurface

File: `frontend/components/ai/GlassSurface.tsx` plus `GlassSurface.css`.

| Capability | Present | Notes |
| --- | --- | --- |
| WebGL renderer | yes | shader-based refraction |
| SVG displacement renderer | yes | fallback path |
| DOM mirror renderer | yes | fallback path |
| Frosted-glass fallback | yes | when neither renderer is usable |
| RGB displacement | yes | red/green/blue offsets |
| Blur, saturation, brightness, opacity | yes | props |
| Shape handling / border radius / width | yes | props |
| Responsive sizing | yes | `width="100%"`, auto height in composer |
| Reduced motion / quality gating | partial | composer always uses GlassSurface; the effect is static apart from the surface |

Integration:

- **Composer** (`frontend/components/chat/Composer.tsx`) wraps the text area and the tool row in GlassSurface. The model selector, attachment controls and send/stop button therefore sit on the glass surface. This is the only GlassSurface mount, so it is not applied indiscriminately to every card.
- The landing and settings surfaces use flat CSS panels rather than a second WebGL layer.
- Keyboard use: the composer text area and the model selector inside the surface were focused and typed into in the browser check; focus rings remain visible. Text selection inside the text area is native because the WebGL canvas is a background layer, not an input overlay.

## Responsive checks performed

Browser: local Chromium against the Next.js dev server. Viewports resized with the preview tool; overflow measured as `documentElement.scrollWidth > clientWidth`.

| Viewport | Page | Horizontal overflow | Notes |
| --- | --- | --- | --- |
| 1440×900 | Landing | no | hero content and orb side by side |
| 1366×768 | Landing | no | all five sections present |
| 1024×768 | Landing | no | orb is a background layer; caption hidden for legibility |
| 768×1024 | Landing | no | header does not overflow |
| 390×844 | Landing, chat | no | composer fits above the viewport bottom |
| 375×812 | Chat, settings, images | settings initially overflowed 20px; fixed | header links hidden below 640px; re-checked `scrollWidth == clientWidth` |

Console: no application errors after the backend CORS origin was corrected to include `http://127.0.0.1:3000`. The earlier CORS failures were from a backend started with the default `http://localhost:3000` only.

## Known limitations

- The WebGL frame rate, GPU memory and Lighthouse scores were not measured. The development machine has no browser performance profile set up for these checks.
- The original Solvane reference assets are not in the repository. The current landing composition is preserved as the visual fallback.
- The page CSP allows inline scripts because Next.js requires them; this is documented in `SECURITY.md`.
