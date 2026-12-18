# v2.0.0 Landing page — Implementation Plan

Written 2026-12-11 in the Pick Ma Job redesign project. Facts were checked on 2026-12-11; sources are listed at the end.

**Goal:** Build the v2.0.0 landing page as a separate frontend app in `web/`. It reproduces the seven-chapter scroll prototype (`design/prototype-3d/index.html`) with the final logo (`design/logo/final/`). It works with JavaScript off and with reduced motion, makes no third-party requests, and meets WCAG 2.2 AA. The work happens on a feature branch that merges by PR into `release/v2.0.0`. Nothing is deployed (D-46).

**Out of scope:** the admin page, system pages (404, 500, 403), backend changes, the MCP server and deployment (T12's admin part, T13 in `v2.0.0-prototype/`).

**Tech stack:**
- **Framework:** React 19 and React Router 8 in framework mode, with `ssr: false` and the landing route prerendered.
- **Build and language:** Vite 8, TypeScript in strict mode.
- **Styling:** Tailwind CSS 4 and shadcn/ui, using v1's settings (`base-nova`, `neutral`, CSS variables, Lucide icons).
- **Fonts:** Geist and Geist Mono, self-hosted from Fontsource.
- **Tests:** Vitest with Testing Library, and Playwright with axe-core.

---

## Decisions this plan rests on

The owner numbers these when adding them to `01-product-brief.md`.

| Record | Decision | Source |
|---|---|---|
| D-n | The branch is `release/v2.0.0`, created from master. | Owner, 2026-12-11 |
| D-n | v1 code stays on the branch for now. T01's deletion (`v2.0.0-prototype/`) is deferred. | Owner, 2026-12-11 |
| D-n | Frontend and backend are separate stacks. The frontend uses a frontend framework, not Jinja2. This replaces the server-rendered part of D-32 and T12's templates. | Owner, 2026-12-11 |
| D-n | The frontend framework is React Router 8 with Vite. | Owner, 2026-12-11 (decision card) |
| D-n | Headlines use Geist, so D-69 stands. | Owner, 2026-12-11 |
| D-n | Wordmark B and favicon 2 are final, so D-106 and D-107 move from proposed to decided. | Owner, 2026-12-11 |
| D-n | Work goes on a feature branch and merges into `release/v2.0.0` by PR. | Owner, 2026-12-11 |
| D-n (proposed) | The prototype is the only source of truth for the landing page. Figma is used only to cross-check. | RECOMMENDATION, waiting for the owner's OK |

These also apply:
- D-70: lime accent.
- D-75: one dark theme.
- D-76 to D-89: the chapters and their styles.
- D-82: no demo video.
- D-85: the pill CopyField.
- D-86: plain "9/10 ·" scores.
- T12: no third-party request and a page that renders without JS.
- Brief C6: WCAG 2.2 AA.

---

## Architecture

```
release/v2.0.0  (from master; v1 is untouched)
├── api/ core/ services/ frontend/ …   v1, unchanged
└── web/                                NEW: v2 frontend, no dependency on the Python backend
    ├── react-router.config.ts          ssr: false, prerender: ["/"]
    ├── vite.config.ts                  reactRouter() + tailwindcss()
    ├── app/
    │   ├── root.tsx                    <html>, <head> meta, mode script, skip link
    │   ├── app.css                     Tailwind 4, shadcn tokens (dark only), landing CSS
    │   ├── routes/home.tsx             the landing page: header, 7 chapters, footer
    │   ├── components/ui/button.tsx    shadcn Button plus size "xl"
    │   ├── components/copy-field.tsx   the pill CopyField (D-85)
    │   ├── components/site-header.tsx  logo, chapter bar, "Add to Claude"
    │   ├── components/site-footer.tsx
    │   ├── components/logo.tsx         static SVG, then the animated module
    │   ├── landing/chapters/*.tsx      one component per chapter (A to G)
    │   ├── landing/engine.ts           scroll engine: pinning progress, header bar
    │   ├── landing/scenes/*.ts         filter, chat, setup, message, privacy, coverage
    │   ├── landing/math.ts, draw.ts    shared camera, projection and easing helpers
    │   └── lib/config.ts               CONNECTOR_URL, APP_VERSION
    ├── public/                         favicons, manifest, OG image, logo SVGs
    └── tests/e2e/                      Playwright; unit tests sit beside their files

Build:   npm run build → web/build/client/index.html  (prerendered landing, all text)
                         + assets (JS, CSS, woff2) + __spa-fallback.html for later routes
Serve:   any static file server; later nginx (T13). No Node at runtime.
Browser: the HTML renders without JS → a head script adds .js and .motion or .still
         to <html> → the engine drives the canvases as you scroll.
```

**How a chapter works.** React renders each chapter's markup once, and the build prerenders it. One effect in `home.tsx` starts `engine.ts`. The engine measures the DOM and, on scroll, calls each scene's `render(p)` with progress from 0 to 1, as the prototype does. No React state changes per frame. Reason: it keeps the prototype's maths and timing exactly, and React doesn't re-render 60 times a second.

---

## Dependency graph

```
T01 Scaffold ──► T02 Shell and components ──┬──► T03 Scroll engine ──┬──► T04 Chapter A
                                            │                        └──► T05 Chapters B–F
                                            └──► T06 Chapter G and footer
T04 + T05 + T06 ──► T07 Acceptance checks
```

| Task | Depends on |
|---|---|
| T01 | — |
| T02 | T01 |
| T03 | T02 |
| T04 | T03 |
| T05 | T03 |
| T06 | T02 |
| T07 | T04, T05, T06 |

## Execution order

**T01 → T02 → T03 → T06 → T04 → T05 → T07**

T04 and T05 are independent of each other once T03 is done.

---

## File structure

| Path | Purpose | Task |
|---|---|---|
| `web/package.json`, `package-lock.json` | Dependencies and scripts. Version `2.0.0`, Node `>=22.22` | T01 |
| `web/react-router.config.ts`, `vite.config.ts`, `tsconfig.json` | Build config | T01 |
| `web/components.json` | shadcn settings, copied from v1 | T01 |
| `web/eslint.config.js`, `vitest.config.ts`, `playwright.config.ts` | Lint and tests | T01 |
| `web/app/root.tsx`, `app/app.css` | Document, head and tokens | T02 |
| `web/app/components/*` | Button, CopyField, header, footer, logo | T02 |
| `web/app/lib/logo/pickmajob-logo.js` (+ `.d.ts`) | The animated logo module, copied from `design/logo/final/web/` | T02 |
| `web/public/*` | Favicons, manifest, OG image, logo SVGs | T02 |
| `web/app/landing/engine.ts`, `math.ts`, `draw.ts` | Scroll engine and helpers | T03 |
| `web/app/landing/chapters/filter.tsx`, `scenes/filter.ts` | Chapter A | T04 |
| `web/app/landing/chapters/{chat,add,ask,privacy,limits}.tsx`, `scenes/*.ts` | Chapters B to F | T05 |
| `web/app/landing/chapters/start.tsx` | Chapter G | T06 |
| `web/tests/e2e/*.spec.ts` | Acceptance suite | T07 |
| `CLAUDE.md` | A short section with the `web/` commands | T01 |
| `.gitignore` | `web/node_modules`, `web/build`, `web/.react-router`, test output | T01 |
| `tasks/v2.0.0-landing/` | A copy of this plan and its tasks | T01 |

---

## Monthly cost (ESTIMATE)

**Total: $0/month.**

Formula: hosting $0 (static files on the existing droplet, D-24) + fonts $0 (OFL, self-hosted) + libraries $0 (MIT, ISC and OFL licences) + services $0 (none).

Transfer:
- About 300 KB gzipped at most per first visit. This assumes:
  - the React and React Router runtime is about 100 KB;
  - the scenes are about 20 KB;
  - the two latin woff2 fonts are about 80 KB;
  - the logo module is 6.8 KB (FACT, logo README);
  - the CSS is about 15 KB.
- At 10,000 first visits a month, that is about 3 GB. I assume this fits the droplet's included transfer, which I didn't re-check. T07 measures the real size.

---

## Choices this plan makes (RECOMMENDATIONS; override any of them)

1. **The app goes in `web/`.** Reason: v1's `frontend/` stays in place.
2. **Only `/` is prerendered.** React Router writes an SPA fallback for routes added later, such as admin. Reason: you get static HTML that works without JS (T12), and no Node server runs on the droplet.
3. **Scenes stay plain TypeScript modules** driven by the engine. Reason: see "How a chapter works" above.
4. **shadcn provides only Button for now,** with a new `xl` size (D-89). CopyField, the header and the footer are custom components that use the same tokens. Reason: the landing page needs no other primitives. More get added when the admin page is built.
5. **Tokens keep shadcn's variable names** and take their values from the prototype:
   - `background` #0B0C0F
   - `card` #121419
   - `secondary` and `muted` #1A1D23
   - `border` and `input` #262A32
   - `foreground` #EDEFF2
   - `muted-foreground` #9BA1AB
   - `primary` and `ring` #C8F542
   - `primary-foreground` #0B0C0F

   There is no light mode and no `.dark` class (D-75).
6. **A small inline script in `<head>` sets the mode classes on `<html>` before the first paint.** The classes are `js` plus either `motion` or `still`. Reason: without it, the no-JS layout flashes before React loads. `<html>` gets `suppressHydrationWarning`.
7. **Logo.**
   - The header renders the static primary SVG, with its metadata block removed as the logo README asks. `mountLogo` animates it after hydration.
   - At 600 px wide or less, the header shows the app mark, because the prototype hides the wordmark there.
   - The footer uses the static wordmark.
8. **Differences from the prototype:**
   - Added: a "Skip to content" link, which the brief's accessibility rules require (7.8).
   - Removed: the "Design prototype" footer line and the Google Fonts links.
   - Changed: the logo placeholder becomes the final logo.
9. **The footer version comes from `web/package.json` (`2.0.0`) at build time.** Root `VERSION` stays `1.4.1` while v1 is in place.
10. **This plan and its tasks are also committed to `tasks/v2.0.0-landing/` in the PR,** because the repository keeps its plans per release.
11. **No tags.** The `v1.4.1` tag waits with T01's deletion.

## Known limits

- `https://pickmajob.cc/mcp` is the planned URL (T11). It doesn't exist yet on this branch.
- React Router 8 needs Node 22.22 or newer to build (FACT, npm). The droplet's Node version is unknown, so T13 must check it or build somewhere else.
- T12 (admin) and T13 (deploy) still describe Jinja2 templates and need rewriting for a separate frontend. That isn't part of this plan.
- The footer credits GeoNames (as in the prototype) before T06 of `v2.0.0-prototype/` uses its data.

## Facts checked on 2026-12-11

- **React Router:**
  - 8.5.4 is the latest version. It requires Node `>=22.22.0`, and its peer dependencies are Vite `^7 || ^8` and TypeScript `^5.1 || ^6 || ^7`. Source: the npm registry.
  - With `ssr: false`, `prerender: ["/"]` writes `build/client/index.html` and an SPA fallback, `__spa-fallback.html`. Source: https://unpkg.com/react-router@8.5.3/docs/how-to/pre-rendering.md
- **shadcn/ui:** has an official React Router install guide. Source: https://ui.shadcn.com/docs/installation/react-router
- **Other versions** (npm registry):
  - Vite 8.4.2, needing Node `^20.19 || >=22.12`
  - tailwindcss and @tailwindcss/vite 4.3.5
  - @fontsource-variable/geist and geist-mono 5.3.1
  - @playwright/test 1.66.0
  - @axe-core/playwright 4.14.1
  - Vitest 5.1.2
- **Claude custom connectors:** the steps are Customize > Connectors, "+ Add", "Add custom connector", URL and "Continue", check the name, Sign-in method "No sign-in", then "Add". In a chat: "+", then "Connectors", then the toggle. These match the prototype's six steps. Free plans are limited to one custom connector. Source: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
