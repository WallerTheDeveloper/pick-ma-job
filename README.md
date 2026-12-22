# Pick Ma Job

Pick Ma Job finds job postings that fit you. Version 2 is a rewrite around one shared, searchable corpus of postings.

**Status:** in development. The backend is a skeleton: settings, a health check and a migration runner. Version 1 is in the git history.

## Layout

| Path | Contents |
|------|----------|
| `main.py`, `api/`, `core/`, `services/`, `repositories/` | FastAPI backend |
| `sources/` | Job source fetchers |
| `mcp_server/` | MCP server |
| `db/` | Migration runner and SQL migrations |
| `scripts/`, `deploy/` | Operational scripts and deployment files |
| `tests/` | Backend tests |
| `web/` | Web app |
| `design/` | Design files |
| `ops/agents/` | The agent team that works on this repository |

## Setup

Needs Python 3.12 or newer and PostgreSQL.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
echo 'DATABASE_URL=postgresql://user:password@localhost:5432/pickmajob' > .env
python db/migrate.py
uvicorn main:app --reload
curl http://localhost:8000/healthz
```

`DATABASE_URL` is the only required setting. The others and their defaults are in `core/settings.py`.

## Tests

```bash
pytest
TEST_DATABASE_URL=postgresql://user:password@localhost:5432/pickmajob_test pytest
```

Without `TEST_DATABASE_URL` the database tests are skipped. With it, they work in temporary schemas that they drop.

## Web app

Needs Node 22.22 or newer.

```bash
cd web && npm ci
npm run dev
```

## License

MIT
