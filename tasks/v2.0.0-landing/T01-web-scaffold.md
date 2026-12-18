# Task 01 — Scaffold the web app

**Size:** S  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** —

## Goal

Create an empty `web/` app with React Router 8 and Vite. It must build, prerender `/`, and pass lint, typecheck and tests. Everything else in the plan builds on it.

## Problem

- v2 needs a frontend that is separate from the Python backend and doesn't use Jinja2 (D-n).
- v1's `frontend/` stays in place for now (D-n), so the new app needs its own folder.

## Design

**Branches**
- Create `release/v2.0.0` from `master` and push it.
- Create the feature branch from `release/v2.0.0`. The PR targets `release/v2.0.0`.

**App**
- Use React Router 8 in framework mode, with npm and a committed `package-lock.json`.
- `react-router.config.ts`: `ssr: false`, `prerender: ["/"]`.
- Vite 8 with `@tailwindcss/vite`.
- TypeScript in strict mode, with the alias `@/` → `app/`.
- shadcn: run `init` with v1's `frontend/components.json` settings (`base-nova`, `neutral`, `cssVariables: true`, `iconLibrary: lucide`) and the `@/` aliases.
- Fonts: import `@fontsource-variable/geist` and `@fontsource-variable/geist-mono`. They get bundled, so no font comes from a third-party host.
- `package.json`:
  - `"version": "2.0.0"`
  - `"engines": { "node": ">=22.22" }`
  - scripts: `dev`, `build`, `preview` (static server on `build/client`), `typecheck` (`react-router typegen && tsc`), `lint`, `test` (Vitest), `e2e` (Playwright)
- Tests:
  - ESLint flat config as in v1: typescript-eslint, react-hooks, react-refresh.
  - Vitest with Testing Library and happy-dom.
  - Playwright, with `webServer` serving `build/client` statically.
- `.gitignore`: `web/node_modules`, `web/build`, `web/.react-router`, `web/test-results`, `web/playwright-report`.
- `CLAUDE.md`: add a short "v2 web app (`web/`)" section with the commands.
- Copy `PLAN.md` and the task files to `tasks/v2.0.0-landing/`.

## Acceptance criteria

- [ ] In `web/`, `npm ci && npm run build` writes a prerendered `build/client/index.html` and `build/client/__spa-fallback.html`.
- [ ] `npm run typecheck`, `npm run lint` and `npm test` pass, with at least one test.
- [ ] Outside `web/`, only `CLAUDE.md`, `.gitignore` and `tasks/v2.0.0-landing/` change.
- [ ] Opening the built page makes no request to another host.
