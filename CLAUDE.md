# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Pick Ma Job v2: a FastAPI backend for one shared, searchable corpus of job postings, plus a separate web app in `web/`. v2 is a rewrite in development. The backend is a skeleton so far: settings, `/healthz` and a migration runner. v1 is only in the git history; don't reuse its modules.

## Commands

Needs Python 3.12 or newer and PostgreSQL.

```bash
pip install -r requirements-dev.txt  # Runtime and test dependencies
python db/migrate.py                 # Apply pending migrations; run before starting
uvicorn main:app --reload            # FastAPI on :8000
pytest                               # Backend tests; database tests skip without TEST_DATABASE_URL
pytest tests/test_health.py          # Single test file
```

`DATABASE_URL` is required, in the environment or in `.env`. `core/settings.py` lists the other settings and their defaults.

## Layout

| Path | Purpose |
|------|---------|
| `main.py` | `create_app()`; the lifespan puts the settings and the asyncpg pool on `app.state` |
| `api/routes/` | FastAPI routers |
| `core/` | Settings and shared code |
| `services/` | Business logic |
| `repositories/` | All SQL queries |
| `sources/` | Job source fetchers |
| `mcp_server/` | MCP server |
| `db/migrate.py`, `db/migrations/` | Migration runner and its numbered `.sql` files |
| `scripts/`, `deploy/` | Operational scripts and deployment files |
| `VERSION` | Version string, read at startup |

Migrations run in filename order, one transaction each, and are recorded in `schema_migrations`. Don't edit one that has been applied; add a new file.

## Code Conventions

- Layering: routes call services, services call repositories. Only repositories hold SQL; services don't touch HTTP requests.
- The corpus is shared: job data has no owner, so no `user_id` on its tables or queries
- Domain objects are `frozen=True` dataclasses
- `async/await` for all I/O
- No module-level state except `app` in `main.py`; shared objects live on `app.state`
- Type hints on all function signatures
- Logging via `logging` stdlib, no `print()` statements

## v2 web app (`web/`)

React Router 8 (framework mode) with Vite, separate from the Python backend. `/` is prerendered and there is no Node server at runtime: `web/build/client` is plain static files. Needs Node 22.22 or newer.

```bash
cd web && npm ci
npm run dev                   # Vite dev server on :5173
npm run build                 # Outputs to web/build/client/
npm run preview               # Serves the build on :4173
npm run typecheck
npm run lint
npm test                      # Vitest unit tests, beside their files in app/
npx playwright install chromium  # Once, before the first e2e run
npm run e2e                   # Playwright against the build; run npm run build first
```

## Agent team

BMAD agents run in WSL on a host PC, one Claude Code session and one Telegram bot per agent. Setup and design: `ops/agents/README.md`.
Workflow agents follow `.claude/skills/pmj-ticket-workflow`.

```bash
ops/agents/launch.sh setup            # tools check, Telegram user id, plugin, worktrees
ops/agents/launch.sh set-token <name> # store an agent's bot token
ops/agents/launch.sh set-github-app <client-id> <key.pem>  # store the agents' GitHub App
ops/agents/launch.sh start|stop|restart [name...|dispatcher]
ops/agents/launch.sh status
pytest ops/agents/tests               # roster and launcher tests (need tmux)
(cd ops/agents/channel && bun install && bun test)  # pmj-events channel tests
(cd ops/agents/dispatcher && bun install && bun test)  # dispatcher tests
```
